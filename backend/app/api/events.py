"""Manual event submission + event read (FR-03, FR-38, §4.3).

Manual entry is an authenticated, workspace-scoped operation that reuses the
**same** normalization/persistence/grouping pipeline as the Sentry webhook, so a
manually created incident is indistinguishable downstream from a webhook-created
one (§4.3). This keeps the system fully demonstrable without a live provider
(SRS §8.1, AC-2).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, status

from app.api.deps import CurrentUser, DbSession
from app.intake.normalize import PayloadValidationError, normalize_manual
from app.intake.pipeline import ingest
from app.models.event import Event
from app.schemas.event import EventResponse, ManualEventCreate
from app.schemas.incident import IntakeResult

router = APIRouter(prefix="/api/events", tags=["events"])


@router.post("", response_model=IntakeResult, status_code=status.HTTP_201_CREATED)
def submit_manual_event(
    payload: ManualEventCreate,
    current_user: CurrentUser,
    db: DbSession,
) -> IntakeResult:
    try:
        normalized = normalize_manual(
            title=payload.title,
            service=payload.service,
            environment=payload.environment,
            level=payload.level,
            description=payload.description,
            error_type=payload.error_type,
            error_message=payload.error_message,
            fingerprint=payload.fingerprint,
            trace_id=payload.trace_id,
            occurred_at=payload.occurred_at,
            dedup_key=payload.dedup_key,
        )
    except PayloadValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )

    # The raw submission is retained separately (§9.2) as the event's provenance.
    result = ingest(
        db,
        workspace_id=current_user.workspace_id,
        normalized=normalized,
        raw_payload=payload.model_dump(mode="json"),
    )
    return IntakeResult(
        event_id=result.event.id,
        incident_id=result.incident.id,
        incident_status=result.incident.status,
        incident_severity=result.incident.severity,
        deduplicated=result.deduplicated,
        incident_created=result.incident_created,
    )


@router.get("/{event_id}", response_model=EventResponse)
def get_event(event_id: uuid.UUID, current_user: CurrentUser, db: DbSession) -> Event:
    event = db.get(Event, event_id)
    if event is None or event.workspace_id != current_user.workspace_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found.")
    return event
