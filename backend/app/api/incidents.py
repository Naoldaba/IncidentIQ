"""Incident list, detail, and lifecycle (FR-07, FR-08, FR-37, §10).

All endpoints are authenticated and workspace-scoped (§12): an incident in
another workspace is reported as 404 so the API never leaks cross-tenant
existence. The list endpoint supports the SRS §10 / FR-37 filters (service,
environment, status, severity, time window, related group, free text).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession
from app.incidents.lifecycle import InvalidTransition, apply_transition
from app.knowledge.service import create_from_incident, get_latest_investigation, get_record_for_incident
from app.logging_config import get_logger
from app.models.incident import Incident, TERMINAL_STATUSES
from app.models.workspace import User
from app.schemas.event import EventResponse
from app.schemas.incident import (
    IncidentDetailResponse,
    IncidentResponse,
    IncidentSeverityUpdate,
    IncidentStatusUpdate,
    TimelineEntry,
)

router = APIRouter(prefix="/api/incidents", tags=["incidents"])


def _get_owned_incident(db: DbSession, current_user: User, incident_id: uuid.UUID) -> Incident:
    incident = db.get(Incident, incident_id)
    if incident is None or incident.workspace_id != current_user.workspace_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found.")
    return incident


@router.get("", response_model=list[IncidentResponse])
def list_incidents(
    current_user: CurrentUser,
    db: DbSession,
    service: str | None = Query(default=None, description="Exact service name."),
    environment: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    severity: str | None = Query(default=None),
    q: str | None = Query(default=None, description="Free-text match on the title."),
    since: datetime | None = Query(default=None, description="last_seen_at >= since."),
    until: datetime | None = Query(default=None, description="last_seen_at <= until."),
    related_to: uuid.UUID | None = Query(
        default=None, description="Incidents whose parent is this incident id."
    ),
) -> list[Incident]:
    stmt = select(Incident).where(Incident.workspace_id == current_user.workspace_id)

    if service:
        stmt = stmt.where(Incident.service_name == service)
    if environment:
        stmt = stmt.where(Incident.environment == environment)
    if status_filter:
        stmt = stmt.where(Incident.status == status_filter)
    if severity:
        stmt = stmt.where(Incident.severity == severity.strip().lower())
    if q:
        stmt = stmt.where(Incident.title.ilike(f"%{q.strip()}%"))
    if since:
        stmt = stmt.where(Incident.last_seen_at >= since)
    if until:
        stmt = stmt.where(Incident.last_seen_at <= until)
    if related_to:
        stmt = stmt.where(Incident.parent_incident_id == related_to)

    stmt = stmt.order_by(Incident.last_seen_at.desc())
    return list(db.scalars(stmt))


def _build_timeline(incident: Incident) -> list[TimelineEntry]:
    """Derive a simple timeline from the incident's events (SRS §10).

    Phase 2 timeline = creation + one entry per event, ordered by occurrence.
    Status-change history enters the timeline once the audit trail lands in
    Phase 3 (FR-34).
    """
    entries: list[TimelineEntry] = [
        TimelineEntry(
            kind="incident_created",
            timestamp=incident.first_seen_at,
            title=f"Incident opened — {incident.title}",
            detail=f"Severity {incident.severity}, status {incident.status}.",
            source=incident.origin,
        )
    ]
    for event in sorted(incident.events, key=lambda e: e.occurred_at):
        detail = event.error_message or event.culprit or event.error_type
        entries.append(
            TimelineEntry(
                kind="event",
                timestamp=event.occurred_at,
                title=event.title,
                detail=detail,
                source=event.source,
            )
        )
    entries.sort(key=lambda e: e.timestamp)
    return entries


@router.get("/{incident_id}", response_model=IncidentDetailResponse)
def get_incident(
    incident_id: uuid.UUID, current_user: CurrentUser, db: DbSession
) -> IncidentDetailResponse:
    incident = _get_owned_incident(db, current_user, incident_id)
    events = [EventResponse.model_validate(e) for e in incident.events]
    timeline = _build_timeline(incident)
    base = IncidentResponse.model_validate(incident).model_dump()
    return IncidentDetailResponse(**base, events=events, timeline=timeline)


_logger = get_logger("incidentiq.incidents")


@router.patch("/{incident_id}/status", response_model=IncidentResponse)
def update_status(
    incident_id: uuid.UUID,
    payload: IncidentStatusUpdate,
    current_user: CurrentUser,
    db: DbSession,
) -> Incident:
    incident = _get_owned_incident(db, current_user, incident_id)
    try:
        apply_transition(incident, payload.status)
    except InvalidTransition as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    db.commit()
    db.refresh(incident)

    # Auto-create a draft knowledge record when resolved/closed (AC-17, FR-22).
    if incident.status in TERMINAL_STATUSES:
        try:
            existing = get_record_for_incident(db, incident.id)
            if not existing:
                investigation = get_latest_investigation(db, incident.id)
                create_from_incident(db, incident, investigation=investigation)
                _logger.info(
                    "Auto-created draft knowledge record for incident %s.",
                    incident.id,
                )
        except Exception:  # noqa: BLE001
            _logger.debug(
                "Knowledge record creation skipped for incident %s.",
                incident.id, exc_info=True,
            )

    return incident


@router.patch("/{incident_id}/severity", response_model=IncidentResponse)
def override_severity(
    incident_id: uuid.UUID,
    payload: IncidentSeverityUpdate,
    current_user: CurrentUser,
    db: DbSession,
) -> Incident:
    # Authorized manual severity override (FR-15). The Phase 5 risk engine and
    # audit trail record overrides with rationale; Phase 2 applies the change.
    incident = _get_owned_incident(db, current_user, incident_id)
    incident.severity = payload.severity
    db.commit()
    db.refresh(incident)
    return incident
