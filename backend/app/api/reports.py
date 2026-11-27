"""Investigation report and postmortem endpoints (FR-29, §6.6, §10).

Serves the structured report produced by the Reporting Agent (FR-29). The
report distinguishes facts, hypotheses, recommendations, and unresolved
uncertainty (AC-13, §10).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession
from app.models.investigation import (
    AgentTask,
    Investigation,
    AGENT_REPORTING,
    TASK_SUCCEEDED,
)
from app.schemas.response import InvestigationReportResponse

router = APIRouter(prefix="/api", tags=["reports"])


@router.get(
    "/incidents/{incident_id}/report",
    response_model=InvestigationReportResponse | None,
)
def get_incident_report(
    incident_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
):
    """Get the latest investigation report for an incident (FR-29, §6.6)."""
    investigation = db.scalar(
        select(Investigation)
        .where(
            Investigation.incident_id == incident_id,
            Investigation.workspace_id == current_user.workspace_id,
        )
        .order_by(Investigation.run_number.desc())
        .limit(1)
    )
    if investigation is None:
        return None

    task = db.scalar(
        select(AgentTask).where(
            AgentTask.investigation_id == investigation.id,
            AgentTask.agent_type == AGENT_REPORTING,
            AgentTask.status == TASK_SUCCEEDED,
        )
    )
    if task is None or not task.output_data:
        return None

    return InvestigationReportResponse(**task.output_data)


@router.get(
    "/investigations/{investigation_id}/report",
    response_model=InvestigationReportResponse | None,
)
def get_investigation_report(
    investigation_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
):
    """Get the report for a specific investigation run (FR-29)."""
    investigation = db.get(Investigation, investigation_id)
    if investigation is None or investigation.workspace_id != current_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Investigation not found.",
        )

    task = db.scalar(
        select(AgentTask).where(
            AgentTask.investigation_id == investigation_id,
            AgentTask.agent_type == AGENT_REPORTING,
            AgentTask.status == TASK_SUCCEEDED,
        )
    )
    if task is None or not task.output_data:
        return None

    return InvestigationReportResponse(**task.output_data)
