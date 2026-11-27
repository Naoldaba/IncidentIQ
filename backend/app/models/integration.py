"""Integration record model (SRS §9.1, §8.2).

Phase 1 defines the persistence shape only — integrations are **not yet
connected** (webhook intake is Phase 2, GitHub retrieval Phase 4, notifications
Phase 8). The point of landing the model now is to establish the secure storage
contract: a credential is kept only as an **encrypted reference** server-side and
is never returned to the browser or written to logs (NFR-01, §8.2).

The ciphertext column holds a Fernet-encrypted value produced by
``app.security.crypto``; the plaintext key material lives only in process memory,
derived from ``APP_SECRET``.
"""

from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

# Providers named in the SRS technology stack (§7.1). Stored as a label so new
# providers plug in without a schema change (NFR-12).
PROVIDERS = ("sentry", "github", "gemini", "slack", "smtp", "metrics")

STATUS_DISCONNECTED = "disconnected"
STATUS_CONNECTED = "connected"
STATUS_ERROR = "error"


class Integration(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "integrations"
    __table_args__ = (
        UniqueConstraint("workspace_id", "provider", name="uq_integration_provider"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    # e.g. a GitHub ``owner/repo`` or Sentry org slug. Non-secret.
    connected_account: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Least-privilege scope description (§8.2), e.g. "repo:read".
    permission_scope: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Fernet ciphertext of the credential reference. NEVER serialized to the
    # browser; only the *presence* of a credential is ever exposed.
    encrypted_credential_reference: Mapped[str | None] = mapped_column(Text(), nullable=True)
    connection_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=STATUS_DISCONNECTED,
    )

    workspace: Mapped["Workspace"] = relationship()  # noqa: F821
