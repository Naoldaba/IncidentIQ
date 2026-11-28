"""Sentry webhook intake (FR-03, FR-04, FR-06, FR-18, §8.2, AC-2/3/4).

``POST /api/webhooks/sentry/{workspace_id}`` is authenticated by **signature**,
not a bearer token: Sentry signs the raw body with the shared webhook secret and
we verify it (§8.2). The target workspace is addressed in the URL, so each
workspace configures its Sentry integration to post to its own endpoint.

The handler validates signature → size → JSON → schema, then runs the shared
intake pipeline (normalize, persist-before-dispatch, idempotent grouping). It
acknowledges promptly with a small result object (NFR-04); the investigation run
is dispatched asynchronously in Phase 3.

Signature enforcement is active whenever ``SENTRY_WEBHOOK_SECRET`` is configured.
In the zero-config local/mock mode (no secret) the endpoint accepts unsigned
payloads so the system stays demonstrable from fixtures (SRS §8.1); this is
logged, and production is expected to configure the secret.
"""

from __future__ import annotations

import json
import uuid

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlalchemy import select

from app.api.deps import DbSession
from app.config import get_settings
from app.intake.normalize import (
    MAX_PAYLOAD_BYTES,
    PayloadValidationError,
    normalize_sentry,
)
from app.intake.pipeline import ingest
from app.intake.signatures import SIGNATURE_HEADERS, verify_signature
from app.logging_config import get_logger
from app.models.integration import Integration
from app.models.workspace import Workspace
from app.schemas.incident import IntakeResult
from app.security.crypto import DecryptionError, decrypt_secret

router = APIRouter(prefix="/api/webhooks", tags=["intake"])
logger = get_logger("incidentiq.webhooks")


def _resolve_sentry_secret(db: DbSession, workspace_id: uuid.UUID) -> str | None:
    """Return the Sentry webhook secret for a workspace (Phase 9.5).

    Priority: workspace Integration record > global env var > None.
    """
    row = db.scalars(
        select(Integration).where(
            Integration.workspace_id == workspace_id,
            Integration.provider == "sentry",
        )
    ).first()
    if row and row.encrypted_credential_reference:
        try:
            import json as _json
            raw = decrypt_secret(row.encrypted_credential_reference)
            try:
                creds = _json.loads(raw)
                ws = creds.get("webhook_secret", "")
            except (ValueError, TypeError):
                ws = raw
            if ws:
                return ws
        except DecryptionError:
            logger.warning("Could not decrypt Sentry credential for workspace %s.", workspace_id)

    settings = get_settings()
    return settings.sentry_webhook_secret or None


def _extract_signature(request: Request) -> str | None:
    for header in SIGNATURE_HEADERS:
        value = request.headers.get(header)
        if value:
            return value
    return None


@router.post(
    "/sentry/{workspace_id}",
    response_model=IntakeResult,
    status_code=status.HTTP_202_ACCEPTED,
)
async def sentry_webhook(
    workspace_id: uuid.UUID,
    request: Request,
    db: DbSession,
) -> IntakeResult:
    body = await request.body()

    # Payload size guard (FR-04) — before parsing/persisting.
    if len(body) > MAX_PAYLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Webhook payload exceeds the maximum accepted size.",
        )

    # The workspace must exist. (Signature auth does not identify the workspace,
    # so we verify it here before doing any work.)
    workspace = db.get(Workspace, workspace_id)
    if workspace is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Unknown workspace."
        )

    # Signature authentication (FR-18, §8.2). Try the workspace's Integration
    # record first, then fall back to the global env var.
    secret = _resolve_sentry_secret(db, workspace_id)
    if secret:
        provided = _extract_signature(request)
        if not verify_signature(secret, body, provided):
            logger.warning("Rejected Sentry webhook: invalid signature (ws=%s).", workspace_id)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid webhook signature.",
            )
    else:
        logger.warning(
            "Accepting unsigned Sentry webhook (ws=%s): no webhook secret configured.",
            workspace_id,
        )

    # Parse JSON (FR-04). Malformed body -> useful 400 (AC-3).
    try:
        payload = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Webhook body is not valid JSON.",
        )

    # Normalize + validate required fields / supported types (FR-04, AC-3).
    try:
        normalized = normalize_sentry(payload)
    except PayloadValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )

    result = ingest(
        db,
        workspace_id=workspace_id,
        normalized=normalized,
        raw_payload=payload if isinstance(payload, dict) else {"_raw": payload},
    )
    return IntakeResult(
        event_id=result.event.id,
        incident_id=result.incident.id,
        incident_status=result.incident.status,
        incident_severity=result.incident.severity,
        deduplicated=result.deduplicated,
        incident_created=result.incident_created,
    )
