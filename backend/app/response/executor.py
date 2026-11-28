"""Action executor (SRS §7.2, §12, FR-28).

Performs permitted external actions **only after authorization + approval
checks** (§12). The executor is the backend's authoritative gatekeeper —
it validates that the action has been approved and that the action type is
permitted, then dispatches to the appropriate handler.

Production-changing actions (deployments, rollbacks, restarts, infrastructure
changes) are **excluded** (§3.3).
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.models.response import (
    ACTION_GITHUB_ISSUE,
    ActionLog,
    DECISION_APPROVED,
    EXEC_PENDING,
)
from app.response.approvals import ApprovalError, record_execution_result
from app.response.github_issues import create_github_issue
from app.logging_config import get_logger

logger = get_logger("incidentiq.executor")


def execute_action(db: Session, action: ActionLog) -> ActionLog:
    """Execute an approved action and record the outcome (§12)."""
    if action.decision != DECISION_APPROVED:
        raise ApprovalError("Cannot execute an action that has not been approved.")
    if action.execution_outcome != EXEC_PENDING:
        raise ApprovalError("Action has already been executed.")

    if action.action_type == ACTION_GITHUB_ISSUE:
        return _execute_github_issue(db, action)

    raise ApprovalError(f"No executor for action type '{action.action_type}'.")


def _execute_github_issue(db: Session, action: ActionLog) -> ActionLog:
    """Create a GitHub issue from an approved action (FR-28)."""
    details = action.action_details or {}
    repo = details.get("repo_full_name")
    title = details.get("title", "IncidentIQ: Investigation follow-up")
    body = details.get("body", "")

    if not repo:
        return record_execution_result(
            db, action,
            success=False,
            error="No repository specified for GitHub issue creation.",
        )

    try:
        result = create_github_issue(
            repo, title=title, body=body,
            db=db, workspace_id=action.workspace_id,
        )
        return record_execution_result(
            db, action,
            success=True,
            external_reference=str(result.get("number", "")),
            external_url=result.get("html_url"),
        )
    except Exception as exc:
        logger.warning("GitHub issue creation failed: %s", exc)
        return record_execution_result(
            db, action,
            success=False,
            error=f"{type(exc).__name__}: {exc}",
        )
