"""Agent-task runner (SRS §6.3, §6.7, §6.8, FR-11, FR-13, FR-35, NFR-14).

Executes one already-claimed ``AgentTask``. The runner owns all authority and
persistence the agent is denied: it enforces execution budgets (FR-13), builds the
scoped context (FR-12), runs the agent, **validates the output against its versioned
schema** and rejects malformed output (FR-11), evaluates any proposed tool request
through the backend policy layer (§6.7), persists evidence with provenance (FR-25,
§9.2), applies bounded retries on transient failure (FR-35), and audits every
outcome (FR-34). It never mutates the incident — a ``Failed`` task leaves incident
data intact (§6.5).
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.audit import (
    ACTOR_AGENT,
    OUTCOME_FAILURE,
    OUTCOME_REJECTED,
    OUTCOME_SUCCESS,
)
from app.models.investigation import (
    TASK_FAILED,
    TASK_RETRYING,
    TASK_SKIPPED,
    TASK_SUCCEEDED,
    AgentTask,
    Evidence,
    Investigation,
    TERMINAL_INVESTIGATION_STATUSES,
)
from app.orchestration.agents.base import OutputSchemaError, validate_output
from app.orchestration.agents.registry import get_agent, is_implemented
from app.orchestration.audit import record_audit
from app.orchestration.budgets import (
    BUDGET_MODEL_CALLS,
    BUDGET_TOOL_CALLS,
    BudgetExceeded,
    evaluate_budget,
    has_iteration_budget,
)
from app.orchestration.context import build_context
from app.orchestration.orchestrator import maybe_finalize
from app.orchestration.policy import evaluate_tool_request
from app.logging_config import get_logger

logger = get_logger("incidentiq.runner")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _finish(task: AgentTask, status: str) -> None:
    task.status = status
    task.finished_at = _now()
    if task.started_at is not None:
        started = task.started_at
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        task.duration_ms = max(0, int((task.finished_at - started).total_seconds() * 1000))


def _persist_evidence(db: Session, task: AgentTask, result) -> list[str]:
    """Write evidence drafts as rows with provenance; return their ids (FR-25)."""
    ids: list[str] = []
    for draft in result.evidence:
        row = Evidence(
            investigation_id=task.investigation_id,
            workspace_id=task.workspace_id,
            produced_by_task_id=task.id,
            source_type=draft.source_type,
            source_reference=draft.source_reference,
            content_summary=draft.content_summary,
            redaction_status=draft.redaction_status,
            relevance_rationale=draft.relevance_rationale,
        )
        db.add(row)
        db.flush()
        ids.append(str(row.id))
    return ids


def _evaluate_tool_requests(
    db: Session,
    task: AgentTask,
    investigation: Investigation,
    result,
    context,
) -> None:
    """Run every proposed tool request through the policy layer + audit it (§6.7).

    AI-generated tool requests are untrusted proposals; the backend decides. Phase 3
    has no executors, so an *allowed* read-only request is recorded (and counts
    against the tool budget) but not executed — the executors land with their
    integrations in later phases. Approval-gated/denied requests are never run here.
    """
    for req in result.tool_requests:
        decision = evaluate_tool_request(req.tool_name, context.policy, arguments=req.arguments)
        outcome = OUTCOME_SUCCESS if decision.allowed else OUTCOME_REJECTED
        record_audit(
            db,
            workspace_id=task.workspace_id,
            actor_kind=ACTOR_AGENT,
            actor_id=task.agent_type,
            actor_label=f"{task.agent_type} agent",
            operation="tool.request.evaluated",
            target_type="tool",
            target_id=req.tool_name,
            outcome=outcome,
            correlation_id=investigation.id,
            metadata={"decision": decision.decision, "reason": decision.reason},
        )
        if decision.allowed:
            investigation.tool_calls_used += 1
            status = evaluate_budget(investigation)
            if BUDGET_TOOL_CALLS in status.exceeded_dimensions:
                raise BudgetExceeded(BUDGET_TOOL_CALLS, "Tool-call budget exhausted.")


def run_task(db: Session, task: AgentTask, worker_id: str) -> AgentTask:
    """Execute one claimed task to a terminal (or retrying) state."""
    investigation = db.get(Investigation, task.investigation_id)
    assert investigation is not None

    # A cancelled/terminal investigation stops producing work; mark the task
    # skipped so the queue drains without running it.
    if investigation.status in TERMINAL_INVESTIGATION_STATUSES:
        _finish(task, TASK_SKIPPED)
        task.error_details = f"Investigation already {investigation.status}."
        db.commit()
        return task

    # --- Budget gate before spending an iteration (FR-13) -------------------
    if not has_iteration_budget(investigation):
        status = evaluate_budget(investigation)
        _finish(task, TASK_SKIPPED)
        task.error_details = status.reason or "Execution budget exhausted."
        record_audit(
            db,
            workspace_id=task.workspace_id,
            actor_kind=ACTOR_AGENT,
            actor_id=task.agent_type,
            operation="agent.task.skipped",
            target_type="agent_task",
            target_id=task.id,
            outcome=OUTCOME_REJECTED,
            correlation_id=investigation.id,
            metadata={"budget": status.usage, "reason": status.reason},
            message="Task skipped: execution budget exhausted.",
        )
        db.commit()
        maybe_finalize(db, investigation)
        return task

    # Each task run consumes one iteration of the bounded loop (FR-13).
    investigation.iterations_used += 1

    if not is_implemented(task.agent_type):
        # Planned but not yet implemented — record as skipped with a reason so the
        # trace is honest (§6.4). Not a failure.
        _finish(task, TASK_SKIPPED)
        task.error_details = f"Agent '{task.agent_type}' is not implemented in this phase."
        record_audit(
            db,
            workspace_id=task.workspace_id,
            actor_kind=ACTOR_AGENT,
            actor_id=task.agent_type,
            operation="agent.task.skipped",
            target_type="agent_task",
            target_id=task.id,
            outcome=OUTCOME_REJECTED,
            correlation_id=investigation.id,
            message=task.error_details,
        )
        db.commit()
        maybe_finalize(db, investigation)
        return task

    agent = get_agent(task.agent_type)
    context = build_context(db, investigation)

    try:
        result = agent.run(context)

        # Account for model usage + enforce the model-call budget (FR-13).
        if result.model_calls:
            investigation.model_calls_used += result.model_calls
            if BUDGET_MODEL_CALLS in evaluate_budget(investigation).exceeded_dimensions:
                raise BudgetExceeded(BUDGET_MODEL_CALLS, "Model-call budget exhausted.")

        # Untrusted tool proposals go through the backend policy layer (§6.7).
        _evaluate_tool_requests(db, task, investigation, result, context)

        # Reject malformed output against the versioned schema (FR-11).
        validate_output(agent, result.output)

        # Persist evidence and backfill the citations the agent grounds in (FR-25).
        evidence_ids = _persist_evidence(db, task, result)
        output = dict(result.output)
        if "evidence_refs" in output and not output["evidence_refs"]:
            output["evidence_refs"] = evidence_ids

        task.output_data = output
        task.schema_version = agent.schema_version
        _finish(task, TASK_SUCCEEDED)

        record_audit(
            db,
            workspace_id=task.workspace_id,
            actor_kind=ACTOR_AGENT,
            actor_id=task.agent_type,
            actor_label=f"{task.agent_type} agent",
            operation="agent.task.succeeded",
            target_type="agent_task",
            target_id=task.id,
            outcome=OUTCOME_SUCCESS,
            correlation_id=investigation.id,
            metadata={
                "schema_version": agent.schema_version,
                "evidence_count": len(evidence_ids),
                "model_calls": result.model_calls,
            },
            message=result.summary,
        )
        db.commit()

    except OutputSchemaError as exc:
        # Deterministic contract violation — escalate immediately, no retry (FR-11).
        _fail_task(db, task, investigation, reason=str(exc), operation="agent.task.rejected")

    except BudgetExceeded as exc:
        # Budget hit mid-run — stop this task, let finalization mark the run partial.
        _finish(task, TASK_SKIPPED)
        task.error_details = str(exc)
        record_audit(
            db,
            workspace_id=task.workspace_id,
            actor_kind=ACTOR_AGENT,
            actor_id=task.agent_type,
            operation="agent.task.skipped",
            target_type="agent_task",
            target_id=task.id,
            outcome=OUTCOME_REJECTED,
            correlation_id=investigation.id,
            metadata={"dimension": exc.dimension},
            message=str(exc),
        )
        db.commit()

    except Exception as exc:  # noqa: BLE001 — transient failure path (FR-35)
        _handle_transient_failure(db, task, investigation, exc)

    maybe_finalize(db, investigation)
    return task


def _fail_task(
    db: Session,
    task: AgentTask,
    investigation: Investigation,
    *,
    reason: str,
    operation: str,
) -> None:
    _finish(task, TASK_FAILED)
    task.error_details = reason
    logger.warning("Task %s (%s) failed: %s", task.id, task.agent_type, reason)
    record_audit(
        db,
        workspace_id=task.workspace_id,
        actor_kind=ACTOR_AGENT,
        actor_id=task.agent_type,
        operation=operation,
        target_type="agent_task",
        target_id=task.id,
        outcome=OUTCOME_FAILURE,
        correlation_id=investigation.id,
        metadata={"retry_count": task.retry_count},
        message=reason,
    )
    db.commit()


def _handle_transient_failure(
    db: Session, task: AgentTask, investigation: Investigation, exc: Exception
) -> None:
    """Bounded retry on a transient failure, else escalate to failed (FR-35)."""
    # Roll back any partial writes from the failed attempt before re-queuing.
    db.rollback()
    task = db.get(AgentTask, task.id)
    investigation = db.get(Investigation, investigation.id)
    reason = f"{type(exc).__name__}: {exc}"

    if task.retry_count < task.max_retries:
        task.retry_count += 1
        task.status = TASK_RETRYING
        task.error_details = reason
        task.worker_id = None
        task.started_at = None
        record_audit(
            db,
            workspace_id=task.workspace_id,
            actor_kind=ACTOR_AGENT,
            actor_id=task.agent_type,
            operation="agent.task.retry",
            target_type="agent_task",
            target_id=task.id,
            outcome=OUTCOME_FAILURE,
            correlation_id=investigation.id,
            metadata={"attempt": task.retry_count, "max_retries": task.max_retries},
            message=reason,
        )
        db.commit()
        return

    _fail_task(db, task, investigation, reason=reason, operation="agent.task.failed")
