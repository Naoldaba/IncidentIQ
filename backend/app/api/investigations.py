"""Investigation trace + audit endpoints (SRS §10, FR-34, AC-16).

All endpoints are authenticated and workspace-scoped (§12): an investigation in
another workspace is reported as 404 so the API never leaks cross-tenant
existence. These feed the Investigation Trace screen (§10) — the run, its agent
tasks (status, delegation rationale, outputs, evidence, retries, errors), the
evidence it gathered, and the audit trail.

Phase 3 is read-only here: investigations are created by intake and advanced by
the worker. Human controls (cancel, approve) arrive with the response/approval
workflow in Phase 7.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession
from app.models.audit import AuditEvent
from app.models.findings import ChangeReference, Hypothesis, IncidentRelation
from app.models.incident import Incident
from app.models.investigation import Investigation, AgentTask, AGENT_HISTORICAL, TASK_SUCCEEDED
from app.models.knowledge import KnowledgeRecord
from app.models.workspace import User
from app.schemas.investigation import (
    AgentTaskResponse,
    AuditEventResponse,
    ChangeReferenceResponse,
    EvidenceResponse,
    HistoricalMatchResponse,
    HypothesisResponse,
    InvestigationFindings,
    InvestigationResponse,
    InvestigationTraceResponse,
    RelatedIncidentResponse,
)

router = APIRouter(prefix="/api", tags=["investigations"])


@router.get("/investigations", response_model=list[InvestigationResponse])
def list_investigations(
    current_user: CurrentUser,
    db: DbSession,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[Investigation]:
    """List the workspace's investigation runs, newest first."""
    stmt = (
        select(Investigation)
        .where(Investigation.workspace_id == current_user.workspace_id)
        .order_by(Investigation.created_at.desc())
        .limit(limit)
    )
    return list(db.scalars(stmt))


@router.get("/audit", response_model=list[AuditEventResponse])
def list_audit_events(
    current_user: CurrentUser,
    db: DbSession,
    limit: int = Query(default=30, ge=1, le=200),
) -> list[AuditEventResponse]:
    """Recent workspace audit events for the activity feed (FR-34)."""
    rows = db.scalars(
        select(AuditEvent)
        .where(AuditEvent.workspace_id == current_user.workspace_id)
        .order_by(AuditEvent.created_at.desc())
        .limit(limit)
    ).all()
    return [
        AuditEventResponse(
            id=r.id,
            actor_kind=r.actor_kind,
            actor_id=r.actor_id,
            actor_label=r.actor_label,
            operation=r.operation,
            target_type=r.target_type,
            target_id=r.target_id,
            outcome=r.outcome,
            correlation_id=r.correlation_id,
            metadata=r.event_metadata,
            message=r.message,
            created_at=r.created_at,
        )
        for r in rows
    ]


def _load_findings(db: DbSession, investigation: Investigation) -> InvestigationFindings:
    """Assemble the Phase 4 findings for one run: relations, changes, hypotheses (§10)."""
    relations = db.scalars(
        select(IncidentRelation)
        .where(IncidentRelation.investigation_id == investigation.id)
        .order_by(IncidentRelation.confidence.desc())
    ).all()
    related_ids = {r.related_incident_id for r in relations}
    incidents = {
        inc.id: inc
        for inc in db.scalars(
            select(Incident).where(Incident.id.in_(related_ids))
        ).all()
    } if related_ids else {}
    related = [
        RelatedIncidentResponse(
            id=r.id,
            related_incident_id=r.related_incident_id,
            related_incident_title=(incidents.get(r.related_incident_id).title
                                    if incidents.get(r.related_incident_id) else None),
            related_incident_service=(incidents.get(r.related_incident_id).service_name
                                      if incidents.get(r.related_incident_id) else None),
            related_incident_severity=(incidents.get(r.related_incident_id).severity
                                       if incidents.get(r.related_incident_id) else None),
            related_incident_status=(incidents.get(r.related_incident_id).status
                                     if incidents.get(r.related_incident_id) else None),
            relation_type=r.relation_type,
            confidence=r.confidence,
            signals=r.signals,
            rationale=r.rationale,
            produced_by_task_id=r.produced_by_task_id,
            created_at=r.created_at,
        )
        for r in relations
    ]

    changes = db.scalars(
        select(ChangeReference)
        .where(ChangeReference.investigation_id == investigation.id)
        .order_by(ChangeReference.confidence.desc())
    ).all()
    hypotheses = db.scalars(
        select(Hypothesis)
        .where(Hypothesis.investigation_id == investigation.id)
        .order_by(Hypothesis.rank)
    ).all()
    # Historical matches — read from the Historical agent's output + knowledge records.
    historical_matches: list[HistoricalMatchResponse] = []
    hist_task = db.scalar(
        select(AgentTask).where(
            AgentTask.investigation_id == investigation.id,
            AgentTask.agent_type == AGENT_HISTORICAL,
            AgentTask.status == TASK_SUCCEEDED,
        )
    )
    if hist_task and hist_task.output_data:
        matched_ids = hist_task.output_data.get("matched_record_ids", [])
        for rid_str in matched_ids:
            try:
                rid = uuid.UUID(rid_str)
            except (ValueError, AttributeError):
                continue
            rec = db.get(KnowledgeRecord, rid)
            if rec is None:
                continue
            similarity = hist_task.output_data.get("top_match_similarity", 0.0)
            historical_matches.append(
                HistoricalMatchResponse(
                    record_id=rec.id,
                    source_incident_id=rec.source_incident_id,
                    title=rec.title,
                    summary=rec.summary[:500],
                    root_cause=rec.root_cause,
                    resolution=rec.resolution,
                    service_name=rec.service_name,
                    environment=rec.environment,
                    severity=rec.severity,
                    incident_type=rec.incident_type,
                    similarity=similarity or 0.0,
                    has_embedding=rec.embedding is not None,
                )
            )

    return InvestigationFindings(
        related_incidents=related,
        change_references=[ChangeReferenceResponse.model_validate(c) for c in changes],
        hypotheses=[HypothesisResponse.model_validate(h) for h in hypotheses],
        historical_matches=historical_matches,
    )


def _get_owned_investigation(
    db: DbSession, current_user: User, investigation_id: uuid.UUID
) -> Investigation:
    investigation = db.get(Investigation, investigation_id)
    if investigation is None or investigation.workspace_id != current_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Investigation not found."
        )
    return investigation


@router.get(
    "/incidents/{incident_id}/investigations",
    response_model=list[InvestigationResponse],
)
def list_incident_investigations(
    incident_id: uuid.UUID, current_user: CurrentUser, db: DbSession
) -> list[Investigation]:
    """List the investigation runs for an incident, newest run first (§6.5)."""
    incident = db.get(Incident, incident_id)
    if incident is None or incident.workspace_id != current_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found."
        )
    stmt = (
        select(Investigation)
        .where(Investigation.incident_id == incident_id)
        .order_by(Investigation.run_number.desc())
    )
    return list(db.scalars(stmt))


@router.get(
    "/investigations/{investigation_id}",
    response_model=InvestigationTraceResponse,
)
def get_investigation_trace(
    investigation_id: uuid.UUID, current_user: CurrentUser, db: DbSession
) -> InvestigationTraceResponse:
    """The full trace: the run plus its agent tasks and gathered evidence (§10)."""
    investigation = _get_owned_investigation(db, current_user, investigation_id)
    base = InvestigationResponse.model_validate(investigation).model_dump()
    tasks = [AgentTaskResponse.model_validate(t) for t in investigation.tasks]
    evidence = [EvidenceResponse.model_validate(e) for e in investigation.evidence]
    findings = _load_findings(db, investigation)
    return InvestigationTraceResponse(
        **base,
        tasks=tasks,
        evidence=evidence,
        related_incidents=findings.related_incidents,
        change_references=findings.change_references,
        hypotheses=findings.hypotheses,
        historical_matches=findings.historical_matches,
    )


@router.get(
    "/incidents/{incident_id}/findings",
    response_model=InvestigationFindings,
)
def get_incident_findings(
    incident_id: uuid.UUID, current_user: CurrentUser, db: DbSession
) -> InvestigationFindings:
    """Findings from the incident's most recent investigation run (§10, FR-16/20/23/24)."""
    incident = db.get(Incident, incident_id)
    if incident is None or incident.workspace_id != current_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found."
        )
    investigation = db.scalar(
        select(Investigation)
        .where(Investigation.incident_id == incident_id)
        .order_by(Investigation.run_number.desc())
        .limit(1)
    )
    if investigation is None:
        return InvestigationFindings()
    return _load_findings(db, investigation)


@router.get(
    "/investigations/{investigation_id}/audit",
    response_model=list[AuditEventResponse],
)
def get_investigation_audit(
    investigation_id: uuid.UUID, current_user: CurrentUser, db: DbSession
) -> list[AuditEventResponse]:
    """The audit trail for one run, correlated by investigation id (FR-34, AC-16)."""
    investigation = _get_owned_investigation(db, current_user, investigation_id)
    rows = db.scalars(
        select(AuditEvent)
        .where(
            AuditEvent.workspace_id == current_user.workspace_id,
            AuditEvent.correlation_id == str(investigation.id),
        )
        .order_by(AuditEvent.created_at)
    ).all()
    return [
        AuditEventResponse(
            id=r.id,
            actor_kind=r.actor_kind,
            actor_id=r.actor_id,
            actor_label=r.actor_label,
            operation=r.operation,
            target_type=r.target_type,
            target_id=r.target_id,
            outcome=r.outcome,
            correlation_id=r.correlation_id,
            metadata=r.event_metadata,
            message=r.message,
            created_at=r.created_at,
        )
        for r in rows
    ]
