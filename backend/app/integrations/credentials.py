"""Workspace-scoped credential resolution (Phase 9.5, §8.2).

Looks up a provider's credential from the workspace Integration record first,
then falls back to the global env var. Credentials are decrypted server-side
and NEVER returned to the browser or logged (NFR-01).
"""

from __future__ import annotations

import json
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.logging_config import get_logger
from app.models.integration import Integration
from app.security.crypto import DecryptionError, decrypt_secret

logger = get_logger("incidentiq.credentials")


def resolve_github_token(db: Session, workspace_id: uuid.UUID) -> str | None:
    """Return the GitHub token: workspace Integration > global env var > None."""
    row = db.scalars(
        select(Integration).where(
            Integration.workspace_id == workspace_id,
            Integration.provider == "github",
        )
    ).first()
    if row and row.encrypted_credential_reference:
        try:
            return decrypt_secret(row.encrypted_credential_reference)
        except DecryptionError:
            logger.warning("Could not decrypt GitHub credential for workspace %s.", workspace_id)

    settings = get_settings()
    return settings.github_token or None


def resolve_sentry_auth_token(db: Session, workspace_id: uuid.UUID) -> str | None:
    """Return the Sentry auth token: workspace Integration > global env var > None."""
    row = db.scalars(
        select(Integration).where(
            Integration.workspace_id == workspace_id,
            Integration.provider == "sentry",
        )
    ).first()
    if row and row.encrypted_credential_reference:
        try:
            raw = decrypt_secret(row.encrypted_credential_reference)
            try:
                creds = json.loads(raw)
                token = creds.get("auth_token", "")
            except (ValueError, TypeError):
                token = ""
            if token:
                return token
        except DecryptionError:
            logger.warning("Could not decrypt Sentry credential for workspace %s.", workspace_id)

    settings = get_settings()
    return settings.sentry_auth_token or None
