"""Phase 8 notification model (SRS §9.1, FR-33/42/43, NFR-16).

Records every notification delivery attempt so the system can track outcomes,
apply bounded retries, and display delivery status in the UI. Delivery retries
must **never block** event intake or investigation processing (NFR-16).
"""

from __future__ import annotations

import uuid

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

# --- Channel types (FR-42, FR-43) -------------------------------------------
CHANNEL_SLACK = "slack"
CHANNEL_EMAIL = "email"
CHANNEL_IN_APP = "in_app"
VALID_CHANNELS = (CHANNEL_SLACK, CHANNEL_EMAIL, CHANNEL_IN_APP)

# --- Notification event kinds (FR-33) ----------------------------------------
KIND_INCIDENT_NEW = "incident_new"
KIND_INCIDENT_STATUS = "incident_status"
KIND_INVESTIGATION_PROGRESS = "investigation_progress"
KIND_INVESTIGATION_COMPLETE = "investigation_complete"
KIND_APPROVAL_REQUEST = "approval_request"
KIND_APPROVAL_DECISION = "approval_decision"
KIND_ACTION_OUTCOME = "action_outcome"
VALID_KINDS = (
    KIND_INCIDENT_NEW,
    KIND_INCIDENT_STATUS,
    KIND_INVESTIGATION_PROGRESS,
    KIND_INVESTIGATION_COMPLETE,
    KIND_APPROVAL_REQUEST,
    KIND_APPROVAL_DECISION,
    KIND_ACTION_OUTCOME,
)

# --- Delivery statuses -------------------------------------------------------
DELIVERY_PENDING = "pending"
DELIVERY_SENT = "sent"
DELIVERY_DELIVERED = "delivered"
DELIVERY_FAILED = "failed"
VALID_DELIVERY_STATUSES = (
    DELIVERY_PENDING,
    DELIVERY_SENT,
    DELIVERY_DELIVERED,
    DELIVERY_FAILED,
)


class Notification(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A notification delivery attempt (FR-33, FR-42, FR-43, NFR-16)."""

    __tablename__ = "notifications"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("incidents.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    investigation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("investigations.id", ondelete="SET NULL"),
        nullable=True,
    )
    action_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("action_logs.id", ondelete="SET NULL"),
        nullable=True,
    )

    channel: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    recipient: Mapped[str] = mapped_column(String(500), nullable=False)
    subject: Mapped[str | None] = mapped_column(String(500), nullable=True)
    body: Mapped[str] = mapped_column(Text(), nullable=False)

    delivery_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=DELIVERY_PENDING, index=True,
    )
    retry_count: Mapped[int] = mapped_column(Integer(), nullable=False, default=0)
    max_retries: Mapped[int] = mapped_column(Integer(), nullable=False, default=3)
    delivery_error: Mapped[str | None] = mapped_column(Text(), nullable=True)

    # Provider-specific message id for idempotency/tracking (FR-43).
    provider_message_id: Mapped[str | None] = mapped_column(
        String(500), nullable=True,
    )

    # Sanitized metadata — never secrets (NFR-01).
    notification_metadata: Mapped[dict | None] = mapped_column(
        "metadata", JSON(), nullable=True,
    )

    sent_at: Mapped[str | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
