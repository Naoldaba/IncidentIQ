"""Intake persistence pipeline (FR-05, FR-06, NFR-02, NFR-14).

The single path both the Sentry webhook and the manual submission flow through
(§4.3 requires manual events to reuse the same pipeline). Responsibilities:

1. Store the raw payload separately (§9.2) for provenance.
2. Enforce idempotency (FR-06): one event per ``(workspace_id, dedup_key)``. A
   repeated delivery returns the existing event and its incident without creating
   a duplicate event or any duplicate downstream action.
3. Match the event to a registered service when possible.
4. Group the event into an incident (FR-07).
5. **Durably persist everything before returning** (NFR-02); the API then
   acknowledges promptly (NFR-04). Asynchronous investigation dispatch is wired
   in Phase 3 — the hook is marked below.

Concurrency (NFR-14): the unique dedup constraint is the backstop. If two
deliveries race past the pre-check, the second commit fails and we resolve to the
already-persisted event instead of double-processing.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.incidents.grouping import find_or_create_incident
from app.intake.normalize import NormalizedEvent
from app.logging_config import get_logger
from app.models.event import Event, RawPayload
from app.models.incident import Incident
from app.models.service import Service
from app.orchestration.orchestrator import create_investigation
from app.risk.service import calculate_risk

logger = get_logger("incidentiq.intake")


@dataclass(frozen=True)
class IntakeResult:
    event: Event
    incident: Incident
    deduplicated: bool
    incident_created: bool


def _find_existing_event(db: Session, workspace_id: uuid.UUID, dedup_key: str) -> Event | None:
    return db.scalar(
        select(Event).where(
            Event.workspace_id == workspace_id,
            Event.dedup_key == dedup_key,
        )
    )


def _match_service(
    db: Session, workspace_id: uuid.UUID, service_name: str, environment: str | None
) -> uuid.UUID | None:
    """Link to a registered service by name (+ environment when provided)."""
    stmt = select(Service).where(
        Service.workspace_id == workspace_id,
        Service.name == service_name,
    )
    if environment:
        stmt = stmt.where(Service.environment == environment)
    service = db.scalars(stmt).first()
    return service.id if service else None


def ingest(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    normalized: NormalizedEvent,
    raw_payload: dict,
) -> IntakeResult:
    """Persist an accepted event idempotently and group it into an incident."""
    # --- Idempotency pre-check (FR-06) -------------------------------------
    existing = _find_existing_event(db, workspace_id, normalized.dedup_key)
    if existing is not None:
        incident = db.get(Incident, existing.incident_id) if existing.incident_id else None
        logger.info(
            "Duplicate event ignored (workspace=%s dedup=%s).",
            workspace_id,
            normalized.dedup_key,
        )
        # incident is non-null in practice (grouping runs in the same txn as the
        # original insert); guard defensively for a partially-written row.
        assert incident is not None
        return IntakeResult(
            event=existing, incident=incident, deduplicated=True, incident_created=False
        )

    # --- Persist raw payload separately (§9.2) -----------------------------
    raw = RawPayload(workspace_id=workspace_id, source=normalized.source, content=raw_payload)
    db.add(raw)
    db.flush()  # assign raw.id without committing yet

    service_id = _match_service(
        db, workspace_id, normalized.service_name, normalized.environment
    )

    # --- Group into an incident (FR-07) ------------------------------------
    incident, created = find_or_create_incident(
        db, workspace_id=workspace_id, normalized=normalized, service_id=service_id
    )
    db.flush()  # assign incident.id

    event = Event(
        workspace_id=workspace_id,
        incident_id=incident.id,
        service_id=service_id,
        source=normalized.source,
        event_type=normalized.event_type,
        dedup_key=normalized.dedup_key,
        external_id=normalized.external_id,
        title=normalized.title,
        level=normalized.level,
        culprit=normalized.culprit,
        service_name=normalized.service_name,
        environment=normalized.environment,
        release=normalized.release,
        platform=normalized.platform,
        error_type=normalized.error_type,
        error_message=normalized.error_message,
        stack_trace=normalized.stack_trace,
        fingerprint=normalized.fingerprint,
        trace_id=normalized.trace_id,
        raw_payload_id=raw.id,
        occurred_at=normalized.occurred_at,
    )
    db.add(event)

    try:
        # Durable persistence BEFORE any async dispatch (NFR-02).
        db.commit()
    except IntegrityError:
        # Lost an idempotency race (NFR-14): another delivery committed the same
        # dedup key first. Resolve to the winning event; create no duplicate.
        db.rollback()
        existing = _find_existing_event(db, workspace_id, normalized.dedup_key)
        if existing is None:
            raise
        incident = db.get(Incident, existing.incident_id)
        assert incident is not None
        logger.info("Idempotency race resolved to existing event %s.", existing.id)
        return IntakeResult(
            event=existing, incident=incident, deduplicated=True, incident_created=False
        )

    db.refresh(event)
    db.refresh(incident)
    logger.info(
        "Accepted event %s -> incident %s (%s, created=%s).",
        event.id,
        incident.id,
        normalized.source,
        created,
    )

    # --- Phase 3: enqueue an investigation for a newly created incident ------
    # The event is already durably persisted and committed above (NFR-02), so a
    # failure to enqueue here can never lose it. Enqueuing is two cheap inserts
    # (a Queued Investigation + an audit row), not agent work, so intake still
    # acknowledges promptly (NFR-04); the worker does the async investigation.
    if created:
        try:
            create_investigation(db, incident)
        except Exception:  # noqa: BLE001 — enqueue is best-effort; never lose the event
            db.rollback()
            logger.exception(
                "Failed to enqueue investigation for incident %s; event is safe.",
                incident.id,
            )
    else:
        # Repeat event attached to existing incident — recalculate risk (§4.7:
        # "whenever material impact information changes"). A rising event_count
        # changes user_impact. This is best-effort; never block intake.
        try:
            calculate_risk(db, incident)
        except Exception:  # noqa: BLE001
            logger.debug(
                "Risk recalculation skipped for incident %s after new event.",
                incident.id,
            )

    return IntakeResult(
        event=event, incident=incident, deduplicated=False, incident_created=created
    )
