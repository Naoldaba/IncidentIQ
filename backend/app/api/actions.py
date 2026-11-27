"""Action review, approval workflow, and GitHub issue creation (FR-27, FR-28, §12).

All endpoints are authenticated and workspace-scoped (§12). The approval workflow
requires explicit human approval before any approval-controlled external action.
Approval records capture the approver, action details, decision, timestamp, and
execution result.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession
from app.models.response import ActionLog, DECISION_PENDING, RemediationPlan
from app.response.approvals import (
    ApprovalError,
    approve_action,
    list_pending_actions,
    propose_action,
    reject_action,
)
from app.response.executor import execute_action
from app.schemas.response import (
    ActionApprovalRequest,
    ActionLogResponse,
    ActionProposalRequest,
    RemediationPlanResponse,
)

router = APIRouter(prefix="/api/actions", tags=["actions"])


@router.get("", response_model=list[ActionLogResponse])
def list_actions(
    current_user: CurrentUser,
    db: DbSession,
    incident_id: uuid.UUID | None = Query(default=None),
    pending_only: bool = Query(default=False),
) -> list[ActionLog]:
    """List actions for the workspace, optionally filtered (§10)."""
    stmt = select(ActionLog).where(
        ActionLog.workspace_id == current_user.workspace_id,
    )
    if incident_id:
        stmt = stmt.where(ActionLog.incident_id == incident_id)
    if pending_only:
        stmt = stmt.where(ActionLog.decision == DECISION_PENDING)
    stmt = stmt.order_by(ActionLog.created_at.desc())
    return list(db.scalars(stmt))


@router.post("", response_model=ActionLogResponse, status_code=status.HTTP_201_CREATED)
def create_action(
    payload: ActionProposalRequest,
    current_user: CurrentUser,
    db: DbSession,
) -> ActionLog:
    """Propose an action requiring approval (FR-27)."""
    try:
        action = propose_action(
            db,
            workspace_id=current_user.workspace_id,
            incident_id=payload.incident_id,
            investigation_id=payload.investigation_id,
            action_type=payload.action_type,
            action_details=payload.action_details,
        )
        db.commit()
        db.refresh(action)
        return action
    except ApprovalError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("/{action_id}", response_model=ActionLogResponse)
def get_action(
    action_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
) -> ActionLog:
    action = db.get(ActionLog, action_id)
    if action is None or action.workspace_id != current_user.workspace_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Action not found.")
    return action


@router.post("/{action_id}/approve", response_model=ActionLogResponse)
def approve(
    action_id: uuid.UUID,
    payload: ActionApprovalRequest,
    current_user: CurrentUser,
    db: DbSession,
) -> ActionLog:
    """Approve a pending action — the action executor runs on approval (FR-27, §12)."""
    try:
        action = approve_action(
            db, action_id, current_user, rationale=payload.rationale,
        )
        action = execute_action(db, action)
        db.commit()
        db.refresh(action)
        return action
    except ApprovalError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


@router.post("/{action_id}/reject", response_model=ActionLogResponse)
def reject(
    action_id: uuid.UUID,
    payload: ActionApprovalRequest,
    current_user: CurrentUser,
    db: DbSession,
) -> ActionLog:
    """Reject a pending action (FR-27, §12)."""
    try:
        action = reject_action(
            db, action_id, current_user, rationale=payload.rationale,
        )
        db.commit()
        db.refresh(action)
        return action
    except ApprovalError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


# --- Remediation plans (read-only, produced by the agent) -------------------

@router.get("/remediations/{incident_id}", response_model=list[RemediationPlanResponse])
def list_remediations(
    incident_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
) -> list[RemediationPlan]:
    """List remediation plans for an incident (FR-26, §10)."""
    stmt = (
        select(RemediationPlan)
        .where(
            RemediationPlan.workspace_id == current_user.workspace_id,
            RemediationPlan.incident_id == incident_id,
        )
        .order_by(RemediationPlan.rank)
    )
    return list(db.scalars(stmt))
