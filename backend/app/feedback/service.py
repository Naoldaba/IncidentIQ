"""Feedback loop service — CRUD, approval gating, knowledge indexing (FR-44, §9.2, AC-21).

Manages the lifecycle of ``FeedbackRecord`` rows:

  - **create** — persist a draft feedback record from user input.
  - **approve** — an authorized user approves the record; only then can it be
    indexed into historical retrieval (FR-44, AC-21).
  - **retire** — remove a record from retrieval without deleting it (audit).
  - **index_into_knowledge** — enrich the linked knowledge record with the
    feedback content (confirmed root cause, resolution outcome, corrections).

Source incident references are always preserved so the feedback trail is
traceable (§9.2).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.logging_config import get_logger
from app.models.feedback import (
    FB_APPROVED,
    FB_DRAFT,
    FB_RETIRED,
    FB_TYPE_CORRECTION,
    FB_TYPE_RESOLUTION,
    FB_TYPE_ROOT_CAUSE,
    FeedbackRecord,
)
from app.models.knowledge import KR_APPROVED, KnowledgeRecord

logger = get_logger("incidentiq.feedback")


class FeedbackError(Exception):
    """Domain error in the feedback workflow."""


def create_feedback(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    incident_id: uuid.UUID,
    author_id: uuid.UUID,
    feedback_type: str,
    content: str,
    investigation_id: uuid.UUID | None = None,
    commit: bool = True,
) -> FeedbackRecord:
    """Create a draft feedback record (FR-44)."""
    record = FeedbackRecord(
        workspace_id=workspace_id,
        incident_id=incident_id,
        investigation_id=investigation_id,
        author_id=author_id,
        feedback_type=feedback_type,
        content=content,
        status=FB_DRAFT,
        is_indexed=False,
    )
    db.add(record)
    if commit:
        db.commit()
        db.refresh(record)
    return record


def approve_feedback(
    db: Session,
    record: FeedbackRecord,
    *,
    user_id: uuid.UUID,
    commit: bool = True,
) -> FeedbackRecord:
    """Approve a draft and optionally index into retrieval (FR-44, AC-21)."""
    if record.status != FB_DRAFT:
        raise FeedbackError(
            f"Only draft records can be approved (current status: {record.status})."
        )
    record.status = FB_APPROVED
    record.approved_by_user_id = user_id
    record.approved_at = datetime.now(timezone.utc)

    _try_index_feedback(db, record)

    if commit:
        db.commit()
        db.refresh(record)
    return record


def retire_feedback(
    db: Session,
    record: FeedbackRecord,
    *,
    commit: bool = True,
) -> FeedbackRecord:
    """Remove a record from retrieval without deleting it (audit trail)."""
    record.status = FB_RETIRED
    record.is_indexed = False
    if commit:
        db.commit()
        db.refresh(record)
    return record


def update_feedback(
    db: Session,
    record: FeedbackRecord,
    *,
    content: str | None = None,
    feedback_type: str | None = None,
    commit: bool = True,
) -> FeedbackRecord:
    """Update a draft feedback record. Only drafts can be edited."""
    if record.status != FB_DRAFT:
        raise FeedbackError("Only draft feedback records can be updated.")
    if content is not None:
        record.content = content
    if feedback_type is not None:
        record.feedback_type = feedback_type
    if commit:
        db.commit()
        db.refresh(record)
    return record


def _try_index_feedback(db: Session, record: FeedbackRecord) -> None:
    """Enrich the linked knowledge record with approved feedback content.

    Only indexes if the knowledge record exists and is itself approved. This
    ensures unapproved outcomes never enter retrieval (AC-21).
    """
    kr = db.scalar(
        select(KnowledgeRecord).where(
            KnowledgeRecord.source_incident_id == record.incident_id,
            KnowledgeRecord.status == KR_APPROVED,
        )
    )
    if kr is None:
        logger.info(
            "No approved knowledge record for incident %s — feedback not indexed.",
            record.incident_id,
        )
        return

    if record.feedback_type == FB_TYPE_ROOT_CAUSE:
        kr.root_cause = record.content
    elif record.feedback_type == FB_TYPE_RESOLUTION:
        kr.resolution = record.content
    elif record.feedback_type == FB_TYPE_CORRECTION:
        kr.lessons_learned = (
            (kr.lessons_learned + "\n" if kr.lessons_learned else "")
            + record.content
        )
    else:
        kr.lessons_learned = (
            (kr.lessons_learned + "\n" if kr.lessons_learned else "")
            + record.content
        )

    record.is_indexed = True

    from app.knowledge.service import re_embed
    re_embed(db, kr, commit=False)

    logger.info(
        "Feedback %s indexed into knowledge record %s.", record.id, kr.id,
    )


def list_feedback(
    db: Session,
    workspace_id: uuid.UUID,
    *,
    incident_id: uuid.UUID | None = None,
    status: str | None = None,
    limit: int = 50,
) -> Sequence[FeedbackRecord]:
    """List feedback records for a workspace, most recent first."""
    stmt = select(FeedbackRecord).where(
        FeedbackRecord.workspace_id == workspace_id,
    )
    if incident_id:
        stmt = stmt.where(FeedbackRecord.incident_id == incident_id)
    if status:
        stmt = stmt.where(FeedbackRecord.status == status)
    stmt = stmt.order_by(FeedbackRecord.created_at.desc()).limit(limit)
    return db.scalars(stmt).all()
