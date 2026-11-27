"""Incident model + lifecycle/severity vocabulary (SRS §9.1, FR-08).

An **Incident** is the unit engineers work with: one or more related events
grouped under a title, with a severity, a lifecycle status, and a timeline
(first/last seen, event count). Grouping (FR-07) attaches new events to an
existing non-terminal incident when their stable signals match; otherwise a new
incident is created.

Lifecycle (FR-08): ``New, Triaging, Investigating, Open, Mitigating, Resolved,
Closed`` with *validated* transitions — the allowed moves are declared in
``VALID_TRANSITIONS`` and enforced by the incident service, never by an LLM
(SRS §6.8). ``Resolved``/``Closed`` are the terminal states; a fresh event that
matches a terminal incident starts a *new* incident rather than silently
reopening a closed one.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

# --- Severity -----------------------------------------------------------------
# The SRS uses Critical/High/Medium/Low as the operational priority vocabulary
# (§Glossary) and requires the Triage Agent to *recommend* an initial severity
# that users may override (FR-14, FR-15). Phase 2 seeds a deterministic default
# from the incoming event level; Phase 4 triage refines it. Priority (P1–P4) is a
# separate, risk-derived concept handled by the Phase 5 risk engine.
SEVERITY_CRITICAL = "critical"
SEVERITY_HIGH = "high"
SEVERITY_MEDIUM = "medium"
SEVERITY_LOW = "low"
VALID_SEVERITIES = (SEVERITY_CRITICAL, SEVERITY_HIGH, SEVERITY_MEDIUM, SEVERITY_LOW)

# Rank used to escalate (never silently downgrade) an incident's severity when a
# more severe event joins the group. Higher = more severe.
SEVERITY_RANK = {
    SEVERITY_LOW: 1,
    SEVERITY_MEDIUM: 2,
    SEVERITY_HIGH: 3,
    SEVERITY_CRITICAL: 4,
}

# --- Lifecycle status (FR-08) -------------------------------------------------
STATUS_NEW = "New"
STATUS_TRIAGING = "Triaging"
STATUS_INVESTIGATING = "Investigating"
STATUS_OPEN = "Open"
STATUS_MITIGATING = "Mitigating"
STATUS_RESOLVED = "Resolved"
STATUS_CLOSED = "Closed"

VALID_STATUSES = (
    STATUS_NEW,
    STATUS_TRIAGING,
    STATUS_INVESTIGATING,
    STATUS_OPEN,
    STATUS_MITIGATING,
    STATUS_RESOLVED,
    STATUS_CLOSED,
)

# Terminal states. A matching event does not re-open these; it opens a new
# incident instead (so resolution/closure stays meaningful).
TERMINAL_STATUSES = frozenset({STATUS_RESOLVED, STATUS_CLOSED})

# States an incident may be in to still absorb new matching events (FR-07).
GROUPABLE_STATUSES = frozenset(set(VALID_STATUSES) - TERMINAL_STATUSES)

# Allowed transitions (FR-08). Reopening from a terminal state is permitted so an
# incident that recurs can be moved back to Open, but that is an explicit,
# audited action rather than an automatic grouping side effect.
VALID_TRANSITIONS: dict[str, frozenset[str]] = {
    STATUS_NEW: frozenset({STATUS_TRIAGING, STATUS_INVESTIGATING, STATUS_CLOSED}),
    STATUS_TRIAGING: frozenset({STATUS_INVESTIGATING, STATUS_OPEN, STATUS_CLOSED}),
    STATUS_INVESTIGATING: frozenset(
        {STATUS_OPEN, STATUS_MITIGATING, STATUS_RESOLVED, STATUS_CLOSED}
    ),
    STATUS_OPEN: frozenset(
        {STATUS_INVESTIGATING, STATUS_MITIGATING, STATUS_RESOLVED, STATUS_CLOSED}
    ),
    STATUS_MITIGATING: frozenset({STATUS_OPEN, STATUS_RESOLVED, STATUS_CLOSED}),
    STATUS_RESOLVED: frozenset({STATUS_OPEN, STATUS_CLOSED}),
    STATUS_CLOSED: frozenset({STATUS_OPEN}),
}


def can_transition(current: str, target: str) -> bool:
    """True if ``current -> target`` is a permitted lifecycle move (FR-08)."""
    return target in VALID_TRANSITIONS.get(current, frozenset())


class Incident(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "incidents"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # The registered service this incident is attributed to, when the incoming
    # event's service name matches one in the catalog. May be null: events can
    # arrive for services that are not registered yet (we still group them by the
    # denormalized ``service_name`` below).
    service_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("services.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text(), nullable=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default=SEVERITY_MEDIUM)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=STATUS_NEW)

    # Denormalized matching signals used for grouping and display even when the
    # service is not registered (FR-07).
    service_name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    environment: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    fingerprint: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    # The stable composite key actually used to match events to this incident.
    grouping_key: Mapped[str] = mapped_column(String(600), nullable=False, index=True)

    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    event_count: Mapped[int] = mapped_column(Integer(), nullable=False, default=0)

    # Parent/related incident reference (§9.1). Correlation (Phase 4) populates
    # the richer IncidentRelation graph; this is the simple parent link.
    parent_incident_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("incidents.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    # How this incident first arose ("sentry" | "manual"), for display/analytics.
    origin: Mapped[str] = mapped_column(String(32), nullable=False, default="sentry")

    events: Mapped[list["Event"]] = relationship(  # noqa: F821
        back_populates="incident",
        order_by="Event.occurred_at",
    )
