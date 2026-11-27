"""Incident notes, corrections, and resolution evidence (FR-32, §4.4, §10).

Authorized users can add notes, correct classifications/severity, record
resolution details, and attach resolution evidence to incidents. The UI
distinguishes user notes from AI-generated findings (§10).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession
from app.models.audit import ACTOR_USER
from app.models.incident import Incident
from app.models.response import IncidentNote
from app.orchestration.audit import record_audit
from app.schemas.response import IncidentNoteCreate, IncidentNoteResponse

router = APIRouter(prefix="/api/incidents", tags=["notes"])


def _get_owned_incident(db, current_user, incident_id: uuid.UUID) -> Incident:
    incident = db.get(Incident, incident_id)
    if incident is None or incident.workspace_id != current_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found.",
        )
    return incident


@router.get("/{incident_id}/notes", response_model=list[IncidentNoteResponse])
def list_notes(
    incident_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
) -> list[IncidentNote]:
    """List all notes for an incident (FR-32, §10)."""
    _get_owned_incident(db, current_user, incident_id)
    stmt = (
        select(IncidentNote)
        .where(
            IncidentNote.workspace_id == current_user.workspace_id,
            IncidentNote.incident_id == incident_id,
        )
        .order_by(IncidentNote.created_at)
    )
    return list(db.scalars(stmt))


@router.post(
    "/{incident_id}/notes",
    response_model=IncidentNoteResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_note(
    incident_id: uuid.UUID,
    payload: IncidentNoteCreate,
    current_user: CurrentUser,
    db: DbSession,
) -> IncidentNote:
    """Add a note, correction, or resolution evidence (FR-32, §4.4)."""
    _get_owned_incident(db, current_user, incident_id)

    note = IncidentNote(
        workspace_id=current_user.workspace_id,
        incident_id=incident_id,
        author_id=current_user.id,
        kind=payload.kind,
        content=payload.content,
        is_resolution_evidence=payload.is_resolution_evidence,
    )
    db.add(note)
    db.flush()

    record_audit(
        db,
        workspace_id=current_user.workspace_id,
        actor_kind=ACTOR_USER,
        actor_id=str(current_user.id),
        actor_label=current_user.name,
        operation=f"note.created.{payload.kind}",
        target_type="incident_note",
        target_id=note.id,
        metadata={
            "incident_id": str(incident_id),
            "kind": payload.kind,
            "is_resolution_evidence": payload.is_resolution_evidence,
        },
        message=f"User added a {payload.kind} to the incident.",
    )
    db.commit()
    db.refresh(note)
    return note
