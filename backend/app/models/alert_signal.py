"""Phase 8 metrics/alert signal model (SRS §9.1, FR-41).

Provider-neutral alert/metric signals normalized and associated with services
and optionally incidents. Unsupported sources are rejected or marked unsupported
at the API layer. The initial implementation uses webhook fixtures or a single
selected provider (§8).
"""

from __future__ import annotations

import uuid

from sqlalchemy import (
    JSON,
    DateTime,
    Float,
    ForeignKey,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

# --- Alert signal statuses ---------------------------------------------------
SIGNAL_NEW = "new"
SIGNAL_ASSOCIATED = "associated"
SIGNAL_DISMISSED = "dismissed"
SIGNAL_UNSUPPORTED = "unsupported"
VALID_SIGNAL_STATUSES = (SIGNAL_NEW, SIGNAL_ASSOCIATED, SIGNAL_DISMISSED, SIGNAL_UNSUPPORTED)

# --- Supported source providers (extensible) ---------------------------------
SOURCE_WEBHOOK = "webhook"
SOURCE_MANUAL = "manual"
VALID_SOURCES = (SOURCE_WEBHOOK, SOURCE_MANUAL)

# --- Alert severity levels ---------------------------------------------------
ALERT_CRITICAL = "critical"
ALERT_WARNING = "warning"
ALERT_INFO = "info"
VALID_ALERT_SEVERITIES = (ALERT_CRITICAL, ALERT_WARNING, ALERT_INFO)


class AlertSignal(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A normalized metrics/alert signal from an external source (FR-41)."""

    __tablename__ = "alert_signals"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    service_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("services.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("incidents.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    source: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    alert_name: Mapped[str] = mapped_column(String(500), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default=ALERT_INFO)
    description: Mapped[str | None] = mapped_column(Text(), nullable=True)

    metric_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    metric_value: Mapped[float | None] = mapped_column(Float(), nullable=True)
    threshold: Mapped[float | None] = mapped_column(Float(), nullable=True)

    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=SIGNAL_NEW, index=True,
    )

    service_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    environment: Mapped[str | None] = mapped_column(String(64), nullable=True)

    occurred_at: Mapped[str | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )

    raw_payload: Mapped[dict | None] = mapped_column(JSON(), nullable=True)
