"""Approval workflow service (SRS §12, FR-27, FR-28).

Approval-controlled actions require explicit human approval before execution.
Approval records capture the approver, action details, decision, timestamp, and
execution result (§12). Production-changing actions are **excluded** (§3.3).

The workflow:
  1. An action is proposed (e.g. by the Remediation Agent recommending GitHub
     issue creation) and an ``ActionLog`` row is created with ``decision=pending``.
  2. An authorized user approves or rejects the action via the API.
  3. On approval, the action executor runs the permitted action and records the
     outcome on the same ``ActionLog`` row.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit import ACTOR_USER, OUTCOME_REJECTED, OUTCOME_SUCCESS
from app.models.response import (
    ACTION_GITHUB_ISSUE,
    ActionLog,
    DECISION_APPROVED,
    DECISION_PENDING,
    DECISION_REJECTED,
    EXEC_FAILED,
    EXEC_PENDING,
    EXEC_SKIPPED,
    EXEC_SUCCESS,
    VALID_ACTION_TYPES,
)
from app.models.workspace import User
from app.orchestration.audit import record_audit
from app.logging_config import get_logger

logger = get_logger("incidentiq.approvals")


class ApprovalError(ValueError):
    pass


def propose_action(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    incident_id: uuid.UUID,
    investigation_id: uuid.UUID | None,
    action_type: str,
    action_details: dict,
) -> ActionLog:
    """Create a pending action awaiting human approval (FR-27)."""
    if action_type not in VALID_ACTION_TYPES:
        raise ApprovalError(f"Unknown action type '{action_type}'.")

    action = ActionLog(
        workspace_id=workspace_id,
        incident_id=incident_id,
        investigation_id=investigation_id,
        action_type=action_type,
        action_details=action_details,
        decision=DECISION_PENDING,
        execution_outcome=EXEC_PENDING,
    )
    db.add(action)
    db.flush()

    record_audit(
        db,
        workspace_id=workspace_id,
        actor_kind="system",
        operation="action.proposed",
        target_type="action_log",
        target_id=action.id,
        correlation_id=investigation_id,
        metadata={"action_type": action_type},
        message=f"Action proposed: {action_type}.",
    )
    return action


def approve_action(
    db: Session,
    action_id: uuid.UUID,
    user: User,
    *,
    rationale: str | None = None,
) -> ActionLog:
    """Approve a pending action (FR-27, §12)."""
    action = db.get(ActionLog, action_id)
    if action is None or action.workspace_id != user.workspace_id:
        raise ApprovalError("Action not found.")
    if action.decision != DECISION_PENDING:
        raise ApprovalError(f"Action is already {action.decision}.")

    action.decision = DECISION_APPROVED
    action.decided_by_user_id = user.id
    action.decided_at = datetime.now(timezone.utc)
    action.decision_rationale = rationale

    record_audit(
        db,
        workspace_id=action.workspace_id,
        actor_kind=ACTOR_USER,
        actor_id=str(user.id),
        actor_label=user.name,
        operation="action.approved",
        target_type="action_log",
        target_id=action.id,
        outcome=OUTCOME_SUCCESS,
        correlation_id=action.investigation_id,
        metadata={"action_type": action.action_type, "rationale": rationale},
        message=f"Action approved by {user.name}.",
    )
    db.flush()
    return action


def reject_action(
    db: Session,
    action_id: uuid.UUID,
    user: User,
    *,
    rationale: str | None = None,
) -> ActionLog:
    """Reject a pending action (FR-27, §12)."""
    action = db.get(ActionLog, action_id)
    if action is None or action.workspace_id != user.workspace_id:
        raise ApprovalError("Action not found.")
    if action.decision != DECISION_PENDING:
        raise ApprovalError(f"Action is already {action.decision}.")

    action.decision = DECISION_REJECTED
    action.decided_by_user_id = user.id
    action.decided_at = datetime.now(timezone.utc)
    action.decision_rationale = rationale
    action.execution_outcome = EXEC_SKIPPED

    record_audit(
        db,
        workspace_id=action.workspace_id,
        actor_kind=ACTOR_USER,
        actor_id=str(user.id),
        actor_label=user.name,
        operation="action.rejected",
        target_type="action_log",
        target_id=action.id,
        outcome=OUTCOME_REJECTED,
        correlation_id=action.investigation_id,
        metadata={"action_type": action.action_type, "rationale": rationale},
        message=f"Action rejected by {user.name}.",
    )
    db.flush()
    return action


def record_execution_result(
    db: Session,
    action: ActionLog,
    *,
    success: bool,
    external_reference: str | None = None,
    external_url: str | None = None,
    error: str | None = None,
) -> ActionLog:
    """Record the execution outcome after an approved action runs (§12)."""
    action.execution_outcome = EXEC_SUCCESS if success else EXEC_FAILED
    action.external_reference = external_reference
    action.external_url = external_url
    action.execution_error = error

    record_audit(
        db,
        workspace_id=action.workspace_id,
        actor_kind="system",
        operation="action.executed",
        target_type="action_log",
        target_id=action.id,
        outcome=OUTCOME_SUCCESS if success else "failure",
        correlation_id=action.investigation_id,
        metadata={
            "action_type": action.action_type,
            "success": success,
            "external_reference": external_reference,
        },
        message=f"Action executed: {'success' if success else 'failed'}.",
    )
    db.flush()
    return action


def list_pending_actions(
    db: Session, workspace_id: uuid.UUID, incident_id: uuid.UUID | None = None,
) -> list[ActionLog]:
    """List pending actions for a workspace, optionally filtered by incident."""
    stmt = select(ActionLog).where(
        ActionLog.workspace_id == workspace_id,
        ActionLog.decision == DECISION_PENDING,
    )
    if incident_id:
        stmt = stmt.where(ActionLog.incident_id == incident_id)
    stmt = stmt.order_by(ActionLog.created_at.desc())
    return list(db.scalars(stmt))
