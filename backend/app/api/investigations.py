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

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession
from app.models.audit import AuditEvent
from app.models.incident import Incident
from app.models.investigation import Investigation
from app.models.workspace import User
from app.schemas.investigation import (
    AgentTaskResponse,
    AuditEventResponse,
    EvidenceResponse,
    InvestigationResponse,
    InvestigationTraceResponse,
)

router = APIRouter(prefix="/api", tags=["investigations"])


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
    return InvestigationTraceResponse(**base, tasks=tasks, evidence=evidence)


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
