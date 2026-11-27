"""Incident grouping over stable signals (FR-07).

A new event joins an existing **non-terminal** incident when its grouping key
matches; otherwise a new incident is opened. The grouping key is a stable
composite of service, environment, and fingerprint — the provider-stable signals
the SRS calls out (§4.1 step 3, FR-07). Resolved/Closed incidents are never
silently reopened: a matching event there starts a fresh incident so resolution
stays meaningful (reopening is an explicit, audited lifecycle action instead).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select

from app.intake.normalize import NormalizedEvent
from app.models.incident import (
    GROUPABLE_STATUSES,
    SEVERITY_RANK,
    STATUS_NEW,
    Incident,
)


def grouping_key(service_name: str, environment: str | None, fingerprint: str) -> str:
    """Stable composite key used to attach events to the same incident (FR-07)."""
    return f"{service_name}::{environment or '-'}::{fingerprint}"


def _as_utc(value: datetime) -> datetime:
    """Coerce a possibly-naive datetime to tz-aware UTC.

    PostgreSQL (``timestamptz``) round-trips aware datetimes, but the SQLite used
    in tests returns naive values; comparing a stored ``last_seen_at`` against a
    freshly normalized (aware) ``occurred_at`` would otherwise raise. We treat a
    naive value as UTC, which matches how timestamps are normalized on the way in.
    """
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _escalate_severity(current: str, incoming: str) -> str:
    """Return the more severe of two severities (never silently downgrade)."""
    if SEVERITY_RANK.get(incoming, 0) > SEVERITY_RANK.get(current, 0):
        return incoming
    return current


def find_or_create_incident(
    db,
    *,
    workspace_id: uuid.UUID,
    normalized: NormalizedEvent,
    service_id: uuid.UUID | None,
) -> tuple[Incident, bool]:
    """Attach the event to a matching open incident, or open a new one.

    Returns ``(incident, created)``. Updates first/last-seen, event count, and
    escalates severity on an existing incident. The incident is added to the
    session but not committed — the caller owns the transaction so the event and
    its incident are persisted atomically (NFR-02).
    """
    key = grouping_key(normalized.service_name, normalized.environment, normalized.fingerprint)

    stmt = (
        select(Incident)
        .where(
            Incident.workspace_id == workspace_id,
            Incident.grouping_key == key,
            Incident.status.in_(tuple(GROUPABLE_STATUSES)),
        )
        .order_by(Incident.created_at.desc())
    )
    incident = db.scalars(stmt).first()

    if incident is not None:
        incident.event_count += 1
        occurred = normalized.occurred_at
        if occurred > _as_utc(incident.last_seen_at):
            incident.last_seen_at = occurred
        if occurred < _as_utc(incident.first_seen_at):
            incident.first_seen_at = occurred
        incident.severity = _escalate_severity(incident.severity, normalized.severity)
        # Link a late-registered service if the incident had none.
        if incident.service_id is None and service_id is not None:
            incident.service_id = service_id
        return incident, False

    incident = Incident(
        workspace_id=workspace_id,
        service_id=service_id,
        title=normalized.title,
        description=normalized.error_message or normalized.stack_trace,
        severity=normalized.severity,
        status=STATUS_NEW,
        service_name=normalized.service_name,
        environment=normalized.environment,
        fingerprint=normalized.fingerprint,
        grouping_key=key,
        first_seen_at=normalized.occurred_at,
        last_seen_at=normalized.occurred_at,
        event_count=1,
        origin=normalized.source,
    )
    db.add(incident)
    return incident, True
