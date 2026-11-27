"""Knowledge Base API endpoints (SRS §10, FR-21/22, §9.2, AC-10/17).

Manages knowledge records derived from resolved incidents. Only approved records
enter retrieval (FR-22, FR-44). All endpoints are authenticated and
workspace-scoped (§12).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession
from app.knowledge.service import (
    approve_record,
    create_from_incident,
    get_latest_investigation,
    get_record_for_incident,
    re_embed,
    retire_record,
    search_similar,
)
from app.models.incident import Incident, STATUS_RESOLVED, STATUS_CLOSED, TERMINAL_STATUSES
from app.models.knowledge import KR_APPROVED, KR_DRAFT, KR_RETIRED, KnowledgeRecord
from app.schemas.knowledge import (
    KnowledgeRecordCreate,
    KnowledgeRecordResponse,
    KnowledgeRecordUpdate,
    KnowledgeSearchRequest,
    SimilarRecordResponse,
)

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


def _to_response(record: KnowledgeRecord) -> KnowledgeRecordResponse:
    return KnowledgeRecordResponse(
        id=record.id,
        workspace_id=record.workspace_id,
        source_incident_id=record.source_incident_id,
        investigation_id=record.investigation_id,
        status=record.status,
        title=record.title,
        summary=record.summary,
        root_cause=record.root_cause,
        resolution=record.resolution,
        lessons_learned=record.lessons_learned,
        service_name=record.service_name,
        environment=record.environment,
        severity=record.severity,
        incident_type=record.incident_type,
        tags=record.tags,
        source_event_count=record.source_event_count,
        source_resolved_at=record.source_resolved_at,
        approved_by_user_id=record.approved_by_user_id,
        approved_at=record.approved_at,
        has_embedding=record.embedding is not None and len(record.embedding) > 0,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _get_owned_record(
    db: DbSession, current_user, record_id: uuid.UUID
) -> KnowledgeRecord:
    record = db.get(KnowledgeRecord, record_id)
    if record is None or record.workspace_id != current_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge record not found."
        )
    return record


@router.get("", response_model=list[KnowledgeRecordResponse])
def list_knowledge_records(
    current_user: CurrentUser,
    db: DbSession,
    record_status: str | None = None,
    service_name: str | None = None,
    limit: int = 50,
) -> list[KnowledgeRecordResponse]:
    """List knowledge records in the workspace (§10)."""
    stmt = (
        select(KnowledgeRecord)
        .where(KnowledgeRecord.workspace_id == current_user.workspace_id)
    )
    if record_status:
        stmt = stmt.where(KnowledgeRecord.status == record_status)
    if service_name:
        stmt = stmt.where(KnowledgeRecord.service_name == service_name)
    stmt = stmt.order_by(KnowledgeRecord.created_at.desc()).limit(limit)
    rows = db.scalars(stmt).all()
    return [_to_response(r) for r in rows]


@router.get("/{record_id}", response_model=KnowledgeRecordResponse)
def get_knowledge_record(
    record_id: uuid.UUID, current_user: CurrentUser, db: DbSession
) -> KnowledgeRecordResponse:
    record = _get_owned_record(db, current_user, record_id)
    return _to_response(record)


@router.post("", response_model=KnowledgeRecordResponse, status_code=201)
def create_knowledge_record(
    body: KnowledgeRecordCreate, current_user: CurrentUser, db: DbSession
) -> KnowledgeRecordResponse:
    """Create a knowledge record from a resolved incident (AC-17).

    The incident must be in a terminal state (Resolved/Closed). If a record
    already exists for the incident, it is returned instead of creating a duplicate.
    """
    incident = db.get(Incident, body.source_incident_id)
    if incident is None or incident.workspace_id != current_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found."
        )
    if incident.status not in TERMINAL_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Incident must be Resolved or Closed (current: {incident.status}).",
        )

    existing = get_record_for_incident(db, incident.id)
    if existing:
        return _to_response(existing)

    investigation = get_latest_investigation(db, incident.id)
    record = create_from_incident(db, incident, investigation=investigation, commit=False)

    if body.title:
        record.title = body.title
    if body.summary:
        record.summary = body.summary
    if body.root_cause is not None:
        record.root_cause = body.root_cause
    if body.resolution is not None:
        record.resolution = body.resolution
    if body.lessons_learned is not None:
        record.lessons_learned = body.lessons_learned
    if body.tags is not None:
        record.tags = body.tags

    db.commit()
    db.refresh(record)
    return _to_response(record)


@router.patch("/{record_id}", response_model=KnowledgeRecordResponse)
def update_knowledge_record(
    record_id: uuid.UUID,
    body: KnowledgeRecordUpdate,
    current_user: CurrentUser,
    db: DbSession,
) -> KnowledgeRecordResponse:
    """Update content fields of a knowledge record."""
    record = _get_owned_record(db, current_user, record_id)
    if body.title is not None:
        record.title = body.title
    if body.summary is not None:
        record.summary = body.summary
    if body.root_cause is not None:
        record.root_cause = body.root_cause
    if body.resolution is not None:
        record.resolution = body.resolution
    if body.lessons_learned is not None:
        record.lessons_learned = body.lessons_learned
    if body.tags is not None:
        record.tags = body.tags

    if record.status == KR_APPROVED:
        re_embed(db, record, commit=False)

    db.commit()
    db.refresh(record)
    return _to_response(record)


@router.post("/{record_id}/approve", response_model=KnowledgeRecordResponse)
def approve_knowledge_record(
    record_id: uuid.UUID, current_user: CurrentUser, db: DbSession
) -> KnowledgeRecordResponse:
    """Approve a draft record — only then is it indexed into retrieval (FR-22, AC-17)."""
    record = _get_owned_record(db, current_user, record_id)
    if record.status == KR_APPROVED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Record is already approved."
        )
    if record.status == KR_RETIRED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Retired records cannot be approved. Create a new record instead.",
        )
    approve_record(db, record, user_id=current_user.id)
    return _to_response(record)


@router.post("/{record_id}/retire", response_model=KnowledgeRecordResponse)
def retire_knowledge_record(
    record_id: uuid.UUID, current_user: CurrentUser, db: DbSession
) -> KnowledgeRecordResponse:
    """Retire a record — removes it from retrieval without deleting (audit)."""
    record = _get_owned_record(db, current_user, record_id)
    if record.status == KR_RETIRED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Record is already retired."
        )
    retire_record(db, record)
    return _to_response(record)


@router.post("/search", response_model=list[SimilarRecordResponse])
def search_knowledge(
    body: KnowledgeSearchRequest, current_user: CurrentUser, db: DbSession
) -> list[SimilarRecordResponse]:
    """Semantic + metadata search over approved knowledge records (FR-21, AC-10)."""
    results = search_similar(
        db,
        current_user.workspace_id,
        body.query,
        service_name=body.service_name,
        environment=body.environment,
        severity=body.severity,
        limit=body.limit,
    )
    return [
        SimilarRecordResponse(record=_to_response(rec), similarity=sim)
        for rec, sim in results
    ]
