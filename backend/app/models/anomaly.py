"""Anomaly model (SRS §9.1, FR-30, §4.5).

An **Anomaly** represents a statistically unusual increase or deviation in
event rates detected by the anomaly detection service. An anomaly alert is
**not automatically an incident** — triage or user review decides (§4.5).

Each anomaly records the baseline it was compared against, the observed rate,
the computed anomaly score, and the configured threshold/sensitivity at the
time of detection (§13.3).
"""

from __future__ import annotations

import uuid

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

# --- Anomaly statuses (§4.5) ------------------------------------------------
# An anomaly starts as "detected", may be promoted to an incident ("promoted"),
# acknowledged without action ("acknowledged"), or dismissed ("dismissed").
ANOMALY_DETECTED = "detected"
ANOMALY_PROMOTED = "promoted"
ANOMALY_ACKNOWLEDGED = "acknowledged"
ANOMALY_DISMISSED = "dismissed"
VALID_ANOMALY_STATUSES = (
    ANOMALY_DETECTED,
    ANOMALY_PROMOTED,
    ANOMALY_ACKNOWLEDGED,
    ANOMALY_DISMISSED,
)

# --- Anomaly category -------------------------------------------------------
CATEGORY_EVENT_RATE = "event_rate"
CATEGORY_ERROR_RATE = "error_rate"
CATEGORY_LATENCY = "latency"
VALID_ANOMALY_CATEGORIES = (CATEGORY_EVENT_RATE, CATEGORY_ERROR_RATE, CATEGORY_LATENCY)


class Anomaly(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A detected anomaly in event/error rates (FR-30, §4.5)."""

    __tablename__ = "anomalies"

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

    service_name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    environment: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    category: Mapped[str] = mapped_column(
        String(32), nullable=False, default=CATEGORY_EVENT_RATE,
    )

    # The anomaly score (0–100) indicating how unusual the deviation is.
    anomaly_score: Mapped[float] = mapped_column(Float(), nullable=False)
    # The sensitivity threshold that was active when this anomaly was detected.
    threshold: Mapped[float] = mapped_column(Float(), nullable=False, default=2.0)

    # Baseline statistics at detection time.
    baseline_mean: Mapped[float] = mapped_column(Float(), nullable=False)
    baseline_stddev: Mapped[float] = mapped_column(Float(), nullable=False)
    observed_value: Mapped[float] = mapped_column(Float(), nullable=False)

    # How many data points the baseline was computed from.
    baseline_window_hours: Mapped[int] = mapped_column(Integer(), nullable=False)
    baseline_data_points: Mapped[int] = mapped_column(Integer(), nullable=False)

    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=ANOMALY_DETECTED, index=True,
    )
    description: Mapped[str | None] = mapped_column(Text(), nullable=True)

    detected_at: Mapped[str | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )

    # Extra metadata (e.g. event type breakdown, contributing services).
    metadata: Mapped[dict | None] = mapped_column(JSON(), nullable=True)
