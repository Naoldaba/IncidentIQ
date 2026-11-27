"""GitHub issue creation (SRS §8.2, FR-28).

Creates a GitHub issue containing the incident summary, severity, relevant
evidence, and investigation link. The token stays server-side (§8.2, NFR-01).

This module is called only by the action executor after a human has approved
the action (FR-27, §12). Production-changing actions remain **prohibited**
(§3.3). The external reference (issue number + URL) is persisted on the
``ActionLog`` row for idempotency.
"""

from __future__ import annotations

import httpx

from app.config import get_settings
from app.logging_config import get_logger

logger = get_logger("incidentiq.github_issues")

_HTTP_TIMEOUT_SECONDS = 10.0


def create_github_issue(
    repo_full_name: str,
    *,
    title: str,
    body: str,
    labels: list[str] | None = None,
) -> dict:
    """Create a GitHub issue on ``repo_full_name`` and return the API response.

    Raises on failure so the caller can record the error. Uses the server-side
    token from configuration; never exposes it to agents or the browser.
    """
    settings = get_settings()
    if not settings.github_configured:
        raise RuntimeError(
            "GitHub token is not configured; cannot create issues. "
            "Set GITHUB_TOKEN to enable issue creation (§8.1)."
        )

    headers = {
        "Authorization": f"Bearer {settings.github_token}",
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
