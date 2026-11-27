"""Knowledge service — CRUD, embedding, and retrieval (FR-21/22, §9.2).

Manages the lifecycle of ``KnowledgeRecord`` rows:

  - **create_from_incident** — auto-generates a draft record when an incident is
    resolved, distilling the investigation findings into a searchable summary.
  - **approve** — marks a record as approved; only then is it indexed into
    retrieval (FR-22, FR-44).
  - **retire** — removes a record from retrieval without deleting it (audit).
  - **embed** — generates and stores the embedding vector.
  - **search_similar** — metadata-filtered semantic retrieval (FR-21).

Embeddings follow the same access and deletion policies as source records (§9.2).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Sequence

from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.knowledge.embeddings import cosine_similarity, embed_text
from app.logging_config import get_logger
from app.models.incident import Incident, STATUS_RESOLVED, STATUS_CLOSED
from app.models.investigation import (
    AgentTask,
    Investigation,
    TASK_SUCCEEDED,
    AGENT_RCA,
    AGENT_TRIAGE,
)
from app.models.findings import Hypothesis
from app.models.knowledge import (
    EMBEDDING_DIMENSIONS,
    KR_APPROVED,
    KR_DRAFT,
    KR_RETIRED,
    KnowledgeRecord,
)

logger = get_logger("incidentiq.knowledge")


def _compose_summary(incident: Incident, investigation: Investigation | None) -> str:
    """Build a searchable text summary from the incident and its investigation."""
    parts = [incident.title]
    if incident.description:
        parts.append(incident.description)
    parts.append(f"Service: {incident.service_name}")
    if incident.environment:
        parts.append(f"Environment: {incident.environment}")
    parts.append(f"Severity: {incident.severity}")

    if investigation and investigation.final_summary:
        parts.append(investigation.final_summary)
    return " | ".join(parts)


def _extract_root_cause(db: Session, investigation: Investigation | None) -> str | None:
    """Pull the top hypothesis statement from the investigation, if any."""
    if investigation is None:
        return None
    hyp = db.scalar(
        select(Hypothesis)
        .where(
            Hypothesis.investigation_id == investigation.id,
            Hypothesis.rank == 1,
        )
        .limit(1)
    )
    return hyp.statement if hyp else None


def _extract_classification(db: Session, investigation: Investigation | None) -> str | None:
    if investigation is None:
        return None
    triage = db.scalar(
        select(AgentTask).where(
            AgentTask.investigation_id == investigation.id,
            AgentTask.agent_type == AGENT_TRIAGE,
            AgentTask.status == TASK_SUCCEEDED,
        )
    )
    if triage and triage.output_data:
        return triage.output_data.get("classification")
    return None


def create_from_incident(
    db: Session,
    incident: Incident,
    *,
    investigation: Investigation | None = None,
    commit: bool = True,
) -> KnowledgeRecord:
    """Auto-create a draft knowledge record from a resolved incident.

    Does not embed yet — embedding happens on approval so only approved records
    consume the embedding budget (FR-22, §9.2).
    """
    summary = _compose_summary(incident, investigation)
    root_cause = _extract_root_cause(db, investigation)
    classification = _extract_classification(db, investigation)

    record = KnowledgeRecord(
        workspace_id=incident.workspace_id,
        source_incident_id=incident.id,
        investigation_id=investigation.id if investigation else None,
        status=KR_DRAFT,
        title=incident.title,
        summary=summary,
        root_cause=root_cause,
        resolution=None,
        lessons_learned=None,
        service_name=incident.service_name,
        environment=incident.environment,
        severity=incident.severity,
        incident_type=classification,
        tags=None,
        source_event_count=incident.event_count,
        source_resolved_at=datetime.now(timezone.utc),
    )
    db.add(record)
    if commit:
        db.commit()
        db.refresh(record)
    return record


def approve_record(
    db: Session,
    record: KnowledgeRecord,
    *,
    user_id: uuid.UUID,
    commit: bool = True,
) -> KnowledgeRecord:
    """Approve a draft and generate its embedding so it enters retrieval (FR-22)."""
    record.status = KR_APPROVED
    record.approved_by_user_id = user_id
    record.approved_at = datetime.now(timezone.utc)

    text = _build_embedding_text(record)
    record.embedding = embed_text(text)

    if commit:
        db.commit()
        db.refresh(record)
    return record


def retire_record(
    db: Session, record: KnowledgeRecord, *, commit: bool = True
) -> KnowledgeRecord:
    """Remove a record from retrieval without deleting it (audit trail)."""
    record.status = KR_RETIRED
    record.embedding = None
    if commit:
        db.commit()
        db.refresh(record)
    return record


def re_embed(db: Session, record: KnowledgeRecord, *, commit: bool = True) -> None:
    """Regenerate the embedding after content changes."""
    if record.status != KR_APPROVED:
        return
    text = _build_embedding_text(record)
    record.embedding = embed_text(text)
    if commit:
        db.commit()


def _build_embedding_text(record: KnowledgeRecord) -> str:
    """Compose the text that gets embedded for similarity search."""
    parts = [record.title, record.summary]
    if record.root_cause:
        parts.append(f"Root cause: {record.root_cause}")
    if record.resolution:
        parts.append(f"Resolution: {record.resolution}")
    if record.lessons_learned:
        parts.append(f"Lessons: {record.lessons_learned}")
    parts.append(f"Service: {record.service_name}")
    if record.incident_type:
        parts.append(f"Type: {record.incident_type}")
    if record.tags:
        parts.append(f"Tags: {', '.join(record.tags)}")
    return " | ".join(parts)


def search_similar(
    db: Session,
    workspace_id: uuid.UUID,
    query_text: str,
    *,
    service_name: str | None = None,
    environment: str | None = None,
    severity: str | None = None,
    limit: int = 10,
    min_similarity: float = 0.05,
) -> list[tuple[KnowledgeRecord, float]]:
    """Retrieve similar approved knowledge records (FR-21).

    Uses metadata filters to narrow candidates, then ranks by cosine similarity
    against the query embedding. Returns ``(record, similarity_score)`` pairs,
    highest first.
    """
    stmt = select(KnowledgeRecord).where(
        KnowledgeRecord.workspace_id == workspace_id,
        KnowledgeRecord.status == KR_APPROVED,
        KnowledgeRecord.embedding.is_not(None),
    )
    if service_name:
        stmt = stmt.where(KnowledgeRecord.service_name == service_name)
    if environment:
        stmt = stmt.where(KnowledgeRecord.environment == environment)
    if severity:
        stmt = stmt.where(KnowledgeRecord.severity == severity)

    candidates = db.scalars(stmt).all()
    if not candidates:
        return []

    query_vec = embed_text(query_text)

    scored: list[tuple[KnowledgeRecord, float]] = []
    for rec in candidates:
        if not rec.embedding or len(rec.embedding) != EMBEDDING_DIMENSIONS:
            continue
        sim = cosine_similarity(query_vec, rec.embedding)
        if sim >= min_similarity:
            scored.append((rec, round(sim, 4)))

    scored.sort(key=lambda x: -x[1])
    return scored[:limit]


def get_latest_investigation(db: Session, incident_id: uuid.UUID) -> Investigation | None:
    """Return the most recent investigation run for an incident."""
    return db.scalar(
        select(Investigation)
        .where(Investigation.incident_id == incident_id)
        .order_by(Investigation.run_number.desc())
        .limit(1)
    )


def get_record_for_incident(
    db: Session, incident_id: uuid.UUID
) -> KnowledgeRecord | None:
    """Return the knowledge record sourced from this incident, if any."""
    return db.scalar(
        select(KnowledgeRecord)
        .where(KnowledgeRecord.source_incident_id == incident_id)
        .order_by(KnowledgeRecord.created_at.desc())
        .limit(1)
    )
