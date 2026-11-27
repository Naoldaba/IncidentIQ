"""Feedback loop API endpoints (FR-44, §9.2, §10, §12).

All endpoints are authenticated and workspace-scoped. Feedback records capture
user corrections, confirmed root causes, and resolution outcomes. Only
approved records are indexed into historical retrieval (AC-21).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentUser, DbSession
from app.feedback.service import (
    FeedbackError,
    approve_feedback,
    create_feedback,
    list_feedback,
    retire_feedback,
    update_feedback,
)
from app.models.feedback import FeedbackRecord
from app.schemas.feedback import (
    FeedbackRecordCreate,
    FeedbackRecordResponse,
    FeedbackRecordUpdate,
)

router = APIRouter(prefix="/api/feedback", tags=["feedback"])


@router.get("", response_model=list[FeedbackRecordResponse])
def list_all(
    current_user: CurrentUser,
    db: DbSession,
    incident_id: uuid.UUID | None = Query(default=None),
    feedback_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, le=200),
) -> list[FeedbackRecord]:
    """List feedback records for the workspace (FR-44, §10)."""
    return list(
        list_feedback(
            db,
            current_user.workspace_id,
            incident_id=incident_id,
            status=feedback_status,
            limit=limit,
        )
    )


@router.post("", response_model=FeedbackRecordResponse, status_code=status.HTTP_201_CREATED)
def create_record(
    payload: FeedbackRecordCreate,
    current_user: CurrentUser,
    db: DbSession,
) -> FeedbackRecord:
    """Create a feedback record (FR-44)."""
    return create_feedback(
        db,
        workspace_id=current_user.workspace_id,
        incident_id=payload.incident_id,
        author_id=current_user.id,
        feedback_type=payload.feedback_type,
        content=payload.content,
        investigation_id=payload.investigation_id,
    )


@router.get("/{record_id}", response_model=FeedbackRecordResponse)
def get_record(
    record_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
) -> FeedbackRecord:
    record = db.get(FeedbackRecord, record_id)
    if record is None or record.workspace_id != current_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Feedback record not found.",
        )
    return record


@router.patch("/{record_id}", response_model=FeedbackRecordResponse)
def update_record(
    record_id: uuid.UUID,
    payload: FeedbackRecordUpdate,
    current_user: CurrentUser,
    db: DbSession,
) -> FeedbackRecord:
    """Update a draft feedback record (FR-44)."""
    record = db.get(FeedbackRecord, record_id)
    if record is None or record.workspace_id != current_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Feedback record not found.",
        )
    try:
        return update_feedback(
            db, record,
            content=payload.content,
            feedback_type=payload.feedback_type,
        )
    except FeedbackError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )


@router.post("/{record_id}/approve", response_model=FeedbackRecordResponse)
def approve_record(
    record_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
) -> FeedbackRecord:
    """Approve a feedback record — indexes it into retrieval (FR-44, AC-21)."""
    record = db.get(FeedbackRecord, record_id)
    if record is None or record.workspace_id != current_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Feedback record not found.",
        )
    try:
        return approve_feedback(db, record, user_id=current_user.id)
    except FeedbackError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )


@router.post("/{record_id}/retire", response_model=FeedbackRecordResponse)
def retire_record(
    record_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
) -> FeedbackRecord:
    """Retire a feedback record — removes it from retrieval (FR-44, §9.2)."""
    record = db.get(FeedbackRecord, record_id)
    if record is None or record.workspace_id != current_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Feedback record not found.",
        )
    return retire_feedback(db, record)
