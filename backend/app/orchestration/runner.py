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

import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.audit import (
    ACTOR_AGENT,
    OUTCOME_FAILURE,
    OUTCOME_REJECTED,
    OUTCOME_SUCCESS,
)
from app.models.incident import Incident
from app.models.findings import (
    ChangeReference,
    Hypothesis,
    IncidentRelation,
    VALID_CHANGE_TYPES,
    VALID_RELATION_TYPES,
)
from app.models.investigation import (
    AGENT_HISTORICAL,
    AGENT_REPOSITORY,
    TASK_FAILED,
    TASK_RETRYING,
    TASK_SKIPPED,
    TASK_SUCCEEDED,
    AgentTask,
    Evidence,
    Investigation,
    TERMINAL_INVESTIGATION_STATUSES,
)
from app.models.response import ACTION_GITHUB_ISSUE, RemediationPlan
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
from app.orchestration.orchestrator import (
    DelegationRejected,
    delegate_after_task,
    maybe_finalize,
)
from app.orchestration.policy import evaluate_tool_request
from app.orchestration.knowledge_retrieval import fetch_historical_matches
from app.orchestration.prompts import LLM_AGENT_TYPES, PROMPT_VERSION, build_prompt
from app.orchestration.retrieval import fetch_repo_changes
from app.integrations.gemini import get_gemini_client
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


def _persist_findings(db: Session, task: AgentTask, investigation: Investigation, result) -> dict:
    """Persist the typed domain findings an agent produced (FR-16/20/23/24/26).

    Agents never write to the DB (§6.3); the runner writes ``IncidentRelation``,
    ``ChangeReference``, ``Hypothesis``, and ``RemediationPlan`` rows from the
    agent's drafts after the output schema has validated. Returns counts for
    audit metadata.
    """
    counts = {"relations": 0, "change_refs": 0, "hypotheses": 0, "remediations": 0}

    for rel in result.relations:
        if rel.relation_type not in VALID_RELATION_TYPES:
            # A bad enum is malformed output — reject the whole task (FR-11).
            raise OutputSchemaError(
                f"{task.agent_type} produced an unknown relation_type '{rel.relation_type}'."
            )
        try:
            related_id = uuid.UUID(rel.related_incident_id)
        except (ValueError, AttributeError):
            raise OutputSchemaError(
                f"{task.agent_type} produced an invalid related_incident_id."
            )
        db.add(
            IncidentRelation(
                workspace_id=task.workspace_id,
                investigation_id=task.investigation_id,
                produced_by_task_id=task.id,
                source_incident_id=investigation.incident_id,
                related_incident_id=related_id,
                relation_type=rel.relation_type,
                confidence=rel.confidence,
                signals=list(rel.signals),
                rationale=rel.rationale,
            )
        )
        counts["relations"] += 1

    for ref in result.change_refs:
        if ref.change_type not in VALID_CHANGE_TYPES:
            raise OutputSchemaError(
                f"{task.agent_type} produced an unknown change_type '{ref.change_type}'."
            )
        db.add(
            ChangeReference(
                workspace_id=task.workspace_id,
                investigation_id=task.investigation_id,
                incident_id=investigation.incident_id,
                produced_by_task_id=task.id,
                repo_full_name=ref.repo_full_name,
                change_type=ref.change_type,
                external_id=ref.external_id,
                title=ref.title,
                author=ref.author,
                url=ref.url,
                changed_files=list(ref.changed_files),
                changed_at=_parse_changed_at(ref.changed_at),
                confidence=ref.confidence,
                signals=list(ref.signals),
                correlation_rationale=ref.correlation_rationale,
                is_proof=False,  # correlation is never proof (FR-20, §13.3)
            )
        )
        counts["change_refs"] += 1

    for hyp in result.hypotheses:
        db.add(
            Hypothesis(
                workspace_id=task.workspace_id,
                investigation_id=task.investigation_id,
                incident_id=investigation.incident_id,
                produced_by_task_id=task.id,
                rank=hyp.rank,
                statement=hyp.statement,
                rationale=hyp.rationale,
                supporting_evidence=list(hyp.supporting_evidence),
                contradicting_evidence=list(hyp.contradicting_evidence),
                missing_information=list(hyp.missing_information),
                confidence=hyp.confidence,
            )
        )
        counts["hypotheses"] += 1

    for rem in result.remediations:
        db.add(
            RemediationPlan(
                workspace_id=task.workspace_id,
                incident_id=investigation.incident_id,
                investigation_id=task.investigation_id,
                produced_by_task_id=task.id,
                title=rem.title,
                description=rem.description,
                expected_benefit=rem.expected_benefit,
                risk_assessment=rem.risk_assessment,
                prerequisites=list(rem.prerequisites),
                verification_steps=list(rem.verification_steps),
                rollback_considerations=rem.rollback_considerations,
                rank=rem.rank,
                confidence=rem.confidence,
            )
        )
        counts["remediations"] += 1

    return counts


def _parse_changed_at(value: str | None):
    if not value:
        return None
    from datetime import datetime

    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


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


def _maybe_call_gemini(
    task: AgentTask,
    investigation: Investigation,
    context,
) -> object:
    """Call Gemini for LLM-powered agents; inject analysis into context (§7.1).

    Returns the context unchanged when Gemini is not configured, the agent is
    deterministic, or the call fails. Graceful degradation (§8.1).
    """
    if task.agent_type not in LLM_AGENT_TYPES:
        return context

    client = get_gemini_client()
    if not client.configured:
        return context

    prompt = build_prompt(task.agent_type, context)
    if prompt is None:
        return context

    logger.info(
        "Calling Gemini for %s agent (investigation %s)",
        task.agent_type,
        investigation.id,
    )
    response = client.analyze(prompt, prompt_version=PROMPT_VERSION)

    if response is None:
        logger.info(
            "Gemini returned no result for %s; using deterministic fallback.",
            task.agent_type,
        )
        return context

    from dataclasses import replace

    return replace(context, llm_analysis=response.content)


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
        # Repository Intelligence needs external context the backend fetches on its
        # behalf (the agent never holds a token, §8.2). Policy-gated + budgeted.
        if task.agent_type == AGENT_REPOSITORY:
            context = fetch_repo_changes(db, investigation, task, context)

        # Historical Intelligence needs knowledge-base context pre-fetched by the
        # backend (FR-21, §6.3). The agent never touches the DB.
        if task.agent_type == AGENT_HISTORICAL:
            context = fetch_historical_matches(db, investigation, task, context)

        # Call Gemini for LLM-powered agents when configured (§7.1). The model
        # call happens here in the runner — agents never hold secrets or call
        # external services (§6.3, §8.2). The analysis is injected into the
        # context; agents use it to enrich their deterministic output.
        context = _maybe_call_gemini(task, investigation, context)

        result = agent.run(context)

        # Account for model usage + enforce the model-call budget (FR-13).
        # The agent reports its own model_calls; the runner adds 1 when it
        # called Gemini on the agent's behalf (§7.1, §6.8).
        effective_model_calls = result.model_calls
        if context.llm_analysis is not None:
            effective_model_calls += 1
        if effective_model_calls:
            investigation.model_calls_used += effective_model_calls
            if BUDGET_MODEL_CALLS in evaluate_budget(investigation).exceeded_dimensions:
                raise BudgetExceeded(BUDGET_MODEL_CALLS, "Model-call budget exhausted.")

        # Untrusted tool proposals go through the backend policy layer (§6.7).
        _evaluate_tool_requests(db, task, investigation, result, context)

        # Reject malformed output against the versioned schema (FR-11).
        validate_output(agent, result.output)

        # Persist evidence and backfill the citations the agent grounds in (FR-25).
        evidence_ids = _persist_evidence(db, task, result)
        # Persist the typed domain findings (relations/changes/hypotheses) the
        # agent produced; a bad enum here is malformed output and rejects the task.
        finding_counts = _persist_findings(db, task, investigation, result)

        # Auto-propose GitHub issue creation when Remediation recommends it (FR-28).
        if task.agent_type == "remediation":
            _maybe_propose_github_issue(db, task, investigation, result.output)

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
                "model_calls": effective_model_calls,
                "gemini_used": context.llm_analysis is not None,
                **finding_counts,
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

    # On success, let the orchestrator decide what to delegate next (FR-10, §6.4)
    # before we check for finalization — new tasks keep the run alive.
    db.refresh(task)
    investigation = db.get(Investigation, task.investigation_id)
    if task.status == TASK_SUCCEEDED and investigation is not None:
        try:
            delegate_after_task(db, investigation, task)
        except DelegationRejected as exc:
            logger.info("Delegation after task %s rejected: %s", task.id, exc)
            db.rollback()
        except Exception:  # noqa: BLE001 — delegation must never crash the worker
            logger.exception("Delegation after task %s failed.", task.id)
            db.rollback()
        investigation = db.get(Investigation, task.investigation_id)

    if investigation is not None:
        maybe_finalize(db, investigation)
    return task


def _maybe_propose_github_issue(
    db: Session,
    task: AgentTask,
    investigation: Investigation,
    output: dict,
) -> None:
    """If the Remediation Agent recommends a GitHub issue, auto-propose it (FR-28)."""
    if not output.get("has_github_issue_recommendation"):
        return
    summary = output.get("github_issue_summary", "")
    incident = db.get(Incident, investigation.incident_id)
    if incident is None:
        return

    from app.models.service import Service
    service = db.get(Service, incident.service_id) if incident.service_id else None
    repo = service.repo_full_name if service and hasattr(service, "repo_full_name") else None
    if not repo:
        return

    body = (
        f"**IncidentIQ Investigation**\n\n"
        f"**Incident:** {incident.title}\n"
        f"**Severity:** {incident.severity}\n"
        f"**Service:** {incident.service_name}\n\n"
        f"{summary}\n\n"
        f"_Auto-proposed by the Remediation Agent. Requires human approval._"
    )
    from app.response.approvals import propose_action
    propose_action(
        db,
        workspace_id=task.workspace_id,
        incident_id=investigation.incident_id,
        investigation_id=investigation.id,
        action_type=ACTION_GITHUB_ISSUE,
        action_details={
            "repo_full_name": repo,
            "title": f"[IncidentIQ] {incident.title}",
            "body": body,
        },
    )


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
