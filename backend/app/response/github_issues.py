"""GitHub issue creation (SRS §8.2, FR-28).

Creates a GitHub issue containing the incident summary, severity, relevant
evidence, and investigation link. The token stays server-side (§8.2, NFR-01).

This module is called only by the action executor after a human has approved
the action (FR-27, §12). Production-changing actions remain **prohibited**
(§3.3). The external reference (issue number + URL) is persisted on the
``ActionLog`` row for idempotency.
"""

from __future__ import annotations

import re
import uuid

import httpx
from sqlalchemy.orm import Session

from app.config import get_settings
from app.integrations.credentials import resolve_github_token
from app.logging_config import get_logger

logger = get_logger("incidentiq.github_issues")

_HTTP_TIMEOUT_SECONDS = 10.0


_REPO_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")


def create_github_issue(
    repo_full_name: str,
    *,
    title: str,
    body: str,
    labels: list[str] | None = None,
    db: Session | None = None,
    workspace_id: uuid.UUID | None = None,
) -> dict:
    """Create a GitHub issue on ``repo_full_name`` and return the API response.

    Raises on failure so the caller can record the error. Resolves the token
    from the workspace Integration first, then falls back to the global env var.
    Never exposes the token to agents or the browser (§8.2).
    """
    if not _REPO_RE.match(repo_full_name):
        raise ValueError(f"Invalid repository name: {repo_full_name!r}")
    token: str | None = None
    if db is not None and workspace_id is not None:
        token = resolve_github_token(db, workspace_id)
    if not token:
        settings = get_settings()
        token = settings.github_token

    if not token:
        raise RuntimeError(
            "GitHub token is not configured; cannot create issues. "
            "Set GITHUB_TOKEN or configure the GitHub integration (§8.1)."
        )

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "IncidentIQ",
    }

    payload: dict = {"title": title, "body": body}
    if labels:
        payload["labels"] = labels

    with httpx.Client(timeout=_HTTP_TIMEOUT_SECONDS) as http:
        resp = http.post(
            f"https://api.github.com/repos/{repo_full_name}/issues",
            headers=headers,
            json=payload,
        )

    if resp.status_code not in (200, 201):
        raise RuntimeError(
            f"GitHub issue creation returned {resp.status_code}: {resp.text[:300]}"
        )

    data = resp.json()
    logger.info(
        "Created GitHub issue #%s on %s.",
        data.get("number"),
        repo_full_name,
    )
    return data
