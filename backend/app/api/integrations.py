"""Integration settings CRUD (SRS §10, §8.2, FR-36, FR-34).

Lets users configure Sentry, GitHub, Slack, and SMTP integrations per workspace.
Credentials are encrypted before storage and NEVER returned to the browser
(NFR-01). Every mutation is audited (FR-34). Deleting/disconnecting an integration
does NOT disable event intake (FR-36).
"""

from __future__ import annotations

import json
import uuid

import httpx
from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession
from app.config import get_settings
from app.logging_config import get_logger
from app.models.audit import ACTOR_USER
from app.models.integration import (
    PROVIDERS,
    STATUS_CONNECTED,
    STATUS_DISCONNECTED,
    STATUS_ERROR,
    Integration,
)
from app.orchestration.audit import record_audit
from app.schemas.integration import (
    IntegrationCreate,
    IntegrationOut,
    IntegrationTestResult,
    IntegrationUpdate,
)
from app.security.crypto import DecryptionError, decrypt_secret, encrypt_secret

router = APIRouter(prefix="/api/integrations", tags=["integrations"])
logger = get_logger("incidentiq.integrations")

_HTTP_TIMEOUT = 10.0
_GITHUB_REPOS_PER_PAGE = 100


def _github_headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "IncidentIQ",
    }


def _to_out(row: Integration) -> IntegrationOut:
    return IntegrationOut(
        id=row.id,
        workspace_id=row.workspace_id,
        provider=row.provider,
        connected_account=row.connected_account,
        permission_scope=row.permission_scope,
        connection_status=row.connection_status,
        has_credential=row.encrypted_credential_reference is not None,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _get_owned(db: DbSession, user: CurrentUser, integration_id: uuid.UUID) -> Integration:
    row = db.get(Integration, integration_id)
    if row is None or row.workspace_id != user.workspace_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Integration not found.")
    return row


# -- List -------------------------------------------------------------------

@router.get("", response_model=list[IntegrationOut])
def list_integrations(current_user: CurrentUser, db: DbSession) -> list[IntegrationOut]:
    stmt = (
        select(Integration)
        .where(Integration.workspace_id == current_user.workspace_id)
        .order_by(Integration.provider)
    )
    return [_to_out(r) for r in db.scalars(stmt)]


# -- Create / upsert -------------------------------------------------------

@router.post("", response_model=IntegrationOut, status_code=status.HTTP_201_CREATED)
def create_integration(
    payload: IntegrationCreate, current_user: CurrentUser, db: DbSession
) -> IntegrationOut:
    existing = db.scalars(
        select(Integration).where(
            Integration.workspace_id == current_user.workspace_id,
            Integration.provider == payload.provider,
        )
    ).first()

    if existing:
        # Upsert — update the existing record for this provider.
        if payload.connected_account is not None:
            existing.connected_account = payload.connected_account
        if payload.credential:
            existing.encrypted_credential_reference = encrypt_secret(payload.credential)
        if payload.permission_scope is not None:
            existing.permission_scope = payload.permission_scope
        existing.connection_status = STATUS_CONNECTED
        record_audit(
            db,
            workspace_id=current_user.workspace_id,
            actor_kind=ACTOR_USER,
            actor_id=str(current_user.id),
            actor_label=current_user.name,
            operation="integration.updated",
            target_type="integration",
            target_id=existing.id,
            metadata={"provider": payload.provider},
        )
        db.commit()
        db.refresh(existing)
        return _to_out(existing)

    row = Integration(
        workspace_id=current_user.workspace_id,
        provider=payload.provider,
        connected_account=payload.connected_account,
        permission_scope=payload.permission_scope,
        encrypted_credential_reference=(
            encrypt_secret(payload.credential) if payload.credential else None
        ),
        connection_status=STATUS_CONNECTED if payload.credential else STATUS_DISCONNECTED,
    )
    db.add(row)
    record_audit(
        db,
        workspace_id=current_user.workspace_id,
        actor_kind=ACTOR_USER,
        actor_id=str(current_user.id),
        actor_label=current_user.name,
        operation="integration.created",
        target_type="integration",
        target_id=row.id,
        metadata={"provider": payload.provider},
    )
    db.commit()
    db.refresh(row)
    return _to_out(row)


# -- Update -----------------------------------------------------------------

@router.patch("/{integration_id}", response_model=IntegrationOut)
def update_integration(
    integration_id: uuid.UUID,
    payload: IntegrationUpdate,
    current_user: CurrentUser,
    db: DbSession,
) -> IntegrationOut:
    row = _get_owned(db, current_user, integration_id)

    if payload.connected_account is not None:
        row.connected_account = payload.connected_account
    if payload.credential is not None:
        row.encrypted_credential_reference = encrypt_secret(payload.credential)
        row.connection_status = STATUS_CONNECTED
    if payload.clear_credential:
        row.encrypted_credential_reference = None
        row.connection_status = STATUS_DISCONNECTED
    if payload.permission_scope is not None:
        row.permission_scope = payload.permission_scope
    if payload.connection_status is not None:
        row.connection_status = payload.connection_status

    record_audit(
        db,
        workspace_id=current_user.workspace_id,
        actor_kind=ACTOR_USER,
        actor_id=str(current_user.id),
        actor_label=current_user.name,
        operation="integration.updated",
        target_type="integration",
        target_id=row.id,
        metadata={"provider": row.provider},
    )
    db.commit()
    db.refresh(row)
    return _to_out(row)


# -- Delete (disconnect) ----------------------------------------------------

@router.delete("/{integration_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def delete_integration(
    integration_id: uuid.UUID, current_user: CurrentUser, db: DbSession
) -> None:
    row = _get_owned(db, current_user, integration_id)
    record_audit(
        db,
        workspace_id=current_user.workspace_id,
        actor_kind=ACTOR_USER,
        actor_id=str(current_user.id),
        actor_label=current_user.name,
        operation="integration.deleted",
        target_type="integration",
        target_id=row.id,
        metadata={"provider": row.provider},
    )
    db.delete(row)
    db.commit()


# -- Test connection ---------------------------------------------------------

@router.post("/{integration_id}/test", response_model=IntegrationTestResult)
def test_integration(
    integration_id: uuid.UUID, current_user: CurrentUser, db: DbSession
) -> IntegrationTestResult:
    row = _get_owned(db, current_user, integration_id)

    if not row.encrypted_credential_reference:
        return IntegrationTestResult(success=False, message="No credential stored.")

    try:
        cred_raw = decrypt_secret(row.encrypted_credential_reference)
    except DecryptionError:
        row.connection_status = STATUS_ERROR
        db.commit()
        return IntegrationTestResult(success=False, message="Stored credential could not be decrypted.")

    result = _test_provider(row.provider, cred_raw, row.connected_account)

    row.connection_status = STATUS_CONNECTED if result.success else STATUS_ERROR
    if result.success and row.provider == "github" and result.details:
        login = result.details.get("login")
        if login:
            row.connected_account = str(login)
    record_audit(
        db,
        workspace_id=current_user.workspace_id,
        actor_kind=ACTOR_USER,
        actor_id=str(current_user.id),
        actor_label=current_user.name,
        operation="integration.tested",
        target_type="integration",
        target_id=row.id,
        metadata={"provider": row.provider, "success": result.success},
    )
    db.commit()
    return result


def _test_provider(
    provider: str, credential: str, connected_account: str | None
) -> IntegrationTestResult:
    if provider == "github":
        return _test_github(credential)
    if provider == "sentry":
        return _test_sentry(credential)
    if provider == "slack":
        return _test_slack(credential)
    if provider == "smtp":
        return IntegrationTestResult(
            success=True, message="SMTP configuration saved. Send a test email to verify delivery."
        )
    return IntegrationTestResult(success=True, message=f"Configuration saved for {provider}.")


def _test_github(token: str) -> IntegrationTestResult:
    try:
        resp = httpx.get(
            "https://api.github.com/user",
            headers=_github_headers(token),
            timeout=_HTTP_TIMEOUT,
        )
    except httpx.HTTPError as exc:
        return IntegrationTestResult(success=False, message=f"Connection failed: {exc}")

    if resp.status_code == 200:
        data = resp.json()
        return IntegrationTestResult(
            success=True,
            message=f"Connected as {data.get('login', 'unknown')}.",
            details={"login": data.get("login"), "scopes": resp.headers.get("x-oauth-scopes", "")},
        )
    if resp.status_code == 401:
        return IntegrationTestResult(success=False, message="Invalid or expired GitHub token.")
    return IntegrationTestResult(success=False, message=f"GitHub returned {resp.status_code}.")


def _test_sentry(credential: str) -> IntegrationTestResult:
    try:
        creds = json.loads(credential)
    except (json.JSONDecodeError, TypeError):
        creds = {"auth_token": credential}

    auth_token = creds.get("auth_token", "")
    if not auth_token:
        return IntegrationTestResult(
            success=True, message="Webhook secret saved. No auth token to test API access."
        )

    try:
        resp = httpx.get(
            "https://sentry.io/api/0/",
            headers={
                "Authorization": f"Bearer {auth_token}",
                "User-Agent": "IncidentIQ",
            },
            timeout=_HTTP_TIMEOUT,
        )
    except httpx.HTTPError as exc:
        return IntegrationTestResult(success=False, message=f"Connection failed: {exc}")

    if resp.status_code == 200:
        return IntegrationTestResult(success=True, message="Sentry API connection successful.")
    if resp.status_code == 401:
        return IntegrationTestResult(success=False, message="Invalid or expired Sentry auth token.")
    return IntegrationTestResult(success=False, message=f"Sentry returned {resp.status_code}.")


def _test_slack(credential: str) -> IntegrationTestResult:
    try:
        creds = json.loads(credential)
    except (json.JSONDecodeError, TypeError):
        creds = {"bot_token": credential}

    bot_token = creds.get("bot_token", "")
    if not bot_token:
        return IntegrationTestResult(success=False, message="No bot token provided.")

    try:
        resp = httpx.post(
            "https://slack.com/api/auth.test",
            headers={
                "Authorization": f"Bearer {bot_token}",
                "User-Agent": "IncidentIQ",
            },
            timeout=_HTTP_TIMEOUT,
        )
    except httpx.HTTPError as exc:
        return IntegrationTestResult(success=False, message=f"Connection failed: {exc}")

    if resp.status_code == 200:
        data = resp.json()
        if data.get("ok"):
            return IntegrationTestResult(
                success=True,
                message=f"Connected to workspace: {data.get('team', 'unknown')}.",
                details={"team": data.get("team"), "user": data.get("user")},
            )
        return IntegrationTestResult(success=False, message=data.get("error", "Slack auth failed."))
    return IntegrationTestResult(success=False, message=f"Slack returned {resp.status_code}.")


# -- GitHub: list accessible repos -------------------------------------------

def _resolve_github_token_for_workspace(db: DbSession, user: CurrentUser) -> str:
    """Return the decrypted GitHub token for the user's workspace, or raise 404."""
    row = db.scalars(
        select(Integration).where(
            Integration.workspace_id == user.workspace_id,
            Integration.provider == "github",
        )
    ).first()
    if not row or not row.encrypted_credential_reference:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No GitHub integration configured. Add a token in Integration Settings.",
        )
    try:
        return decrypt_secret(row.encrypted_credential_reference)
    except DecryptionError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Stored GitHub credential could not be decrypted.",
        )


@router.get("/github/repos")
def list_github_repos(current_user: CurrentUser, db: DbSession) -> list[dict]:
    """List repositories the workspace's GitHub token can access."""
    token = _resolve_github_token_for_workspace(db, current_user)

    all_repos: list[dict] = []
    page = 1
    while True:
        try:
            resp = httpx.get(
                "https://api.github.com/user/repos",
                headers=_github_headers(token),
                params={
                    "per_page": _GITHUB_REPOS_PER_PAGE,
                    "page": page,
                    "sort": "full_name",
                    "affiliation": "owner,collaborator,organization_member",
                },
                timeout=_HTTP_TIMEOUT,
            )
        except httpx.HTTPError as exc:
            if all_repos:
                break
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"GitHub API error: {exc}",
            )

        if resp.status_code == 401:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="GitHub token is invalid or expired.",
            )
        if resp.status_code != 200:
            break

        batch = resp.json()
        if not batch:
            break

        for repo in batch:
            all_repos.append({
                "full_name": repo["full_name"],
                "private": repo.get("private", False),
                "default_branch": repo.get("default_branch", "main"),
                "description": repo.get("description"),
            })

        if len(batch) < _GITHUB_REPOS_PER_PAGE:
            break
        page += 1
        if page > 10:
            break

    return all_repos


@router.get("/github/repos/{owner}/{repo}/check")
def check_github_repo_access(
    owner: str, repo: str, current_user: CurrentUser, db: DbSession
) -> dict:
    """Check if the workspace's GitHub token can access a specific repo."""
    token = _resolve_github_token_for_workspace(db, current_user)
    try:
        resp = httpx.get(
            f"https://api.github.com/repos/{owner}/{repo}",
            headers=_github_headers(token),
            timeout=_HTTP_TIMEOUT,
        )
    except httpx.HTTPError:
        return {"accessible": False, "reason": "Connection failed"}

    if resp.status_code == 200:
        data = resp.json()
        return {
            "accessible": True,
            "full_name": data["full_name"],
            "private": data.get("private", False),
            "default_branch": data.get("default_branch", "main"),
        }
    if resp.status_code == 404:
        return {"accessible": False, "reason": "Repository not found or not accessible"}
    if resp.status_code == 401:
        return {"accessible": False, "reason": "Token is invalid or expired"}
    return {"accessible": False, "reason": f"GitHub returned {resp.status_code}"}


# -- Webhook URL helper ------------------------------------------------------

@router.get("/sentry/webhook-url")
def sentry_webhook_url(current_user: CurrentUser) -> dict:
    settings = get_settings()
    base = f"{settings.api_host}:{settings.api_port}"
    if settings.api_host == "0.0.0.0":
        base = f"localhost:{settings.api_port}"
    url = f"http://{base}/api/webhooks/sentry/{current_user.workspace_id}"
    return {"webhook_url": url, "workspace_id": str(current_user.workspace_id)}
