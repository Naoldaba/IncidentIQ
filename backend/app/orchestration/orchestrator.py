"""The Investigation Orchestrator (SRS §6.1, §6.4, §6.5, FR-09).

The orchestrator is deterministic backend authority: it creates an investigation
run, plans which agents to delegate to (recording selected **and** skipped agents
with a reason, §6.4), creates bounded agent tasks, and finalizes the run by
reconciling task outcomes against the §6.5 state machine. It never reasons with an
LLM and never executes agent work itself — the worker/runner do that (§6.8).

Phase 3 scope: plan and run the stub **Triage** agent end to end. The remaining
specialists are recorded in the plan as *deferred* (selected dynamically from
triage output in Phase 4, FR-10) so the trace is complete and honest without
inventing Phase 4 behavior.
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.audit import ACTOR_ORCHESTRATOR
from app.models.incident import Incident
from app.models.investigation import (
    AGENT_CORRELATION,
    AGENT_HISTORICAL,
    AGENT_RCA,
    AGENT_REMEDIATION,
    AGENT_REPORTING,
    AGENT_REPOSITORY,
    AGENT_TRIAGE,
    INV_COMPLETED,
    INV_FAILED,
    INV_PARTIALLY_COMPLETED,
    INV_PLANNING,
    INV_QUEUED,
    INV_RUNNING,
    RUNNABLE_TASK_STATUSES,
    TASK_FAILED,
    TASK_QUEUED,
    TASK_RUNNING,
    TASK_SUCCEEDED,
    TERMINAL_INVESTIGATION_STATUSES,
    TERMINAL_TASK_STATUSES,
    AgentTask,
    Investigation,
    VALID_AGENT_TYPES,
)
from app.orchestration.audit import record_audit
from app.orchestration.context import build_context
from app.orchestration.knowledge_retrieval import resolve_knowledge_retrieval
from app.orchestration.retrieval import resolve_repo_retrieval
from app.orchestration.states import transition_investigation
from app.risk.service import calculate_risk as _calculate_risk
from app.logging_config import get_logger

logger = get_logger("incidentiq.orchestrator")

# Specialists selected (dynamically) in the first wave after triage; RCA is
# delegated in a second wave once these complete so it reasons over their evidence.
WAVE1_SPECIALISTS = (AGENT_CORRELATION, AGENT_REPOSITORY, AGENT_HISTORICAL)

# Days to look back for recurrence count (Phase 9, §6.4).
_RECURRENCE_WINDOW_DAYS = 30


def _count_prior_incidents(
    db: Session, workspace_id: uuid.UUID, service_name: str,
) -> int:
    """Count prior incidents on the same service in the recurrence window (Phase 9)."""
    from datetime import datetime, timedelta, timezone

    cutoff = datetime.now(timezone.utc) - timedelta(days=_RECURRENCE_WINDOW_DAYS)
    return db.scalar(
        select(func.count())
        .select_from(Incident)
        .where(
            Incident.workspace_id == workspace_id,
            Incident.service_name == service_name,
            Incident.created_at >= cutoff,
        )
    ) or 0


class DelegationRejected(RuntimeError):
    """Raised when a requested delegation would duplicate in-flight work (§6.8)."""


def _next_run_number(db: Session, incident_id: uuid.UUID) -> int:
    current = db.scalar(
        select(func.max(Investigation.run_number)).where(
            Investigation.incident_id == incident_id
        )
    )
    return (current or 0) + 1


def create_investigation(
    db: Session, incident: Incident, *, commit: bool = True
) -> Investigation:
    """Create a ``Queued`` investigation run for ``incident`` (FR-09).

    Budgets are copied from configuration onto the row so an in-flight run is
    governed by the budget it started with (FR-13). The worker later claims it for
    planning. This is a cheap pair of inserts — intake can call it without blocking
    acknowledgement (NFR-04).
    """
    settings = get_settings()
    investigation = Investigation(
        workspace_id=incident.workspace_id,
        incident_id=incident.id,
        run_number=_next_run_number(db, incident.id),
        status=INV_QUEUED,
        max_iterations=settings.investigation_max_iterations,
        max_model_calls=settings.investigation_max_model_calls,
        max_tool_calls=settings.investigation_max_tool_calls,
        max_duration_seconds=settings.investigation_max_duration_seconds,
    )
    db.add(investigation)
    db.flush()  # assign investigation.id

    record_audit(
        db,
        workspace_id=incident.workspace_id,
        actor_kind=ACTOR_ORCHESTRATOR,
        actor_label="Investigation Orchestrator",
        operation="investigation.created",
        target_type="investigation",
        target_id=investigation.id,
        correlation_id=investigation.id,
        metadata={"incident_id": str(incident.id), "run_number": investigation.run_number},
        message=f"Investigation run #{investigation.run_number} queued for incident.",
    )
    if commit:
        db.commit()
        db.refresh(investigation)
    return investigation


def enqueue_agent_task(
    db: Session,
    investigation: Investigation,
    *,
    agent_type: str,
    delegation_reason: str,
    input_data: dict | None = None,
    parent_task_id: uuid.UUID | None = None,
) -> AgentTask:
    """Create a queued task for ``agent_type`` with a no-progress guard (FR-13).

    Rejects a delegation that would duplicate a task for the same agent type that
    is still queued or running — a simple circular/no-progress guard so repeated
    delegation cannot pile up unbounded work (§6.8). Phase 4 extends this with
    evidence-aware cycle detection.
    """
    if agent_type not in VALID_AGENT_TYPES:
        raise DelegationRejected(f"Unknown agent type '{agent_type}'.")

    in_flight = db.scalar(
        select(func.count())
        .select_from(AgentTask)
        .where(
            AgentTask.investigation_id == investigation.id,
            AgentTask.agent_type == agent_type,
            AgentTask.status.in_((TASK_QUEUED, TASK_RUNNING)),
        )
    )
    if in_flight:
        raise DelegationRejected(
            f"A '{agent_type}' task is already in flight for this investigation."
        )

    task = AgentTask(
        investigation_id=investigation.id,
        workspace_id=investigation.workspace_id,
        agent_type=agent_type,
        parent_task_id=parent_task_id,
        status=TASK_QUEUED,
        delegation_reason=delegation_reason,
        input_data=input_data,
        max_retries=get_settings().agent_task_max_retries,
    )
    db.add(task)
    db.flush()
    return task


def _build_plan(db: Session, investigation: Investigation) -> dict:
    """Seed the plan with the always-run Triage step (§6.4).

    The specialists are chosen **dynamically** after triage (FR-10) — the plan's
    ``selected`` / ``skipped`` lists grow as :func:`delegate_after_task` records
    each decision with a reason, so the trace stays a faithful, honest record.
    """
    return {
        "strategy": "phase4-dynamic",
        "selected": [
            {
                "agent_type": AGENT_TRIAGE,
                "reason": "Initial classification for every new incident.",
            }
        ],
        "skipped": [],
    }


def plan_investigation(db: Session, investigation: Investigation) -> list[AgentTask]:
    """Plan a claimed (``Planning``) investigation and move it to ``Running`` (§6.5).

    Creates the Triage task, records the plan, stamps ``started_at`` (for the
    duration budget), and audits the planning decision. Idempotent-ish: a run not
    in ``Planning`` is left untouched.
    """
    if investigation.status != INV_PLANNING:
        logger.warning(
            "plan_investigation called on investigation %s in status %s; skipping.",
            investigation.id,
            investigation.status,
        )
        return []

    plan = _build_plan(db, investigation)
    investigation.plan = plan
    if investigation.started_at is None:
        investigation.started_at = func.now()

    task = enqueue_agent_task(
        db,
        investigation,
        agent_type=AGENT_TRIAGE,
        delegation_reason=plan["selected"][0]["reason"],
        input_data={"incident_id": str(investigation.incident_id)},
    )

    transition_investigation(investigation, INV_RUNNING)

    record_audit(
        db,
        workspace_id=investigation.workspace_id,
        actor_kind=ACTOR_ORCHESTRATOR,
        actor_label="Investigation Orchestrator",
        operation="investigation.planned",
        target_type="investigation",
        target_id=investigation.id,
        correlation_id=investigation.id,
        metadata={
            "selected": [s["agent_type"] for s in plan["selected"]],
            "strategy": plan["strategy"],
        },
        message="Investigation planned; Triage delegated.",
    )
    db.commit()
    db.refresh(investigation)
    return [task]


# --------------------------------------------------------------------------- #
# Dynamic delegation (FR-10, §4.2, §6.4)
# --------------------------------------------------------------------------- #
def _record_plan_decisions(
    investigation: Investigation,
    *,
    selected: list[dict],
    skipped: list[dict],
) -> None:
    """Append delegation decisions to the investigation plan (§6.4).

    Reassigns ``plan`` as a new dict so SQLAlchemy detects the JSON mutation.
    """
    plan = dict(investigation.plan or {"selected": [], "skipped": []})
    plan_selected = list(plan.get("selected", []))
    plan_skipped = list(plan.get("skipped", []))
    existing_selected = {s["agent_type"] for s in plan_selected}
    existing_skipped = {s["agent_type"] for s in plan_skipped}
    for s in selected:
        if s["agent_type"] not in existing_selected:
            plan_selected.append(s)
    for s in skipped:
        if s["agent_type"] not in existing_skipped:
            plan_skipped.append(s)
    plan["selected"] = plan_selected
    plan["skipped"] = plan_skipped
    investigation.plan = plan


def _existing_task(
    db: Session, investigation_id: uuid.UUID, agent_type: str
) -> AgentTask | None:
    return db.scalar(
        select(AgentTask).where(
            AgentTask.investigation_id == investigation_id,
            AgentTask.agent_type == agent_type,
        )
    )


def delegate_after_task(
    db: Session, investigation: Investigation, task: AgentTask
) -> list[AgentTask]:
    """Advance the investigation after a task succeeds (FR-10, §6.4).

    The orchestrator — not the agent — decides what runs next. After **triage** it
    dynamically selects specialists. After wave-1, it delegates **RCA**. After RCA,
    it delegates **Remediation**. After Remediation, it delegates **Reporting**.
    Called by the runner only on a successful task.
    """
    if investigation.status in TERMINAL_INVESTIGATION_STATUSES:
        return []
    if task.agent_type == AGENT_TRIAGE:
        _trigger_risk_calculation(db, investigation)
        return _delegate_specialists(db, investigation, task)
    if task.agent_type in WAVE1_SPECIALISTS:
        return _maybe_delegate_rca(db, investigation, task)
    if task.agent_type == AGENT_RCA:
        return _delegate_remediation(db, investigation, task)
    if task.agent_type == AGENT_REMEDIATION:
        return _delegate_reporting(db, investigation, task)
    return []


def _delegate_specialists(
    db: Session, investigation: Investigation, triage_task: AgentTask
) -> list[AgentTask]:
    """Select specialists from triage output + service/integration signals (FR-10).

    Phase 9 refinement (§6.4): delegation uses the Phase 3.5 dependency graph
    and historical patterns as additional context for agent selection. When the
    incident service has many dependents (blast-radius) the correlation reason
    is enriched; when prior incidents recur on the same service the historical
    agent is preferred even without a knowledge base.
    """
    context = build_context(db, investigation)
    selected: list[dict] = []
    skipped: list[dict] = []
    to_enqueue: list[tuple[str, str]] = []  # (agent_type, reason)

    # --- Dependency-aware enrichment (Phase 9, §6.4) -------------------------
    dep_detail = ""
    if context.dependencies:
        n_deps = context.dependencies.transitive_dependency_count
        n_dependents = context.dependencies.transitive_dependent_count
        if n_dependents > 0 or n_deps > 0:
            dep_detail = (
                f" Service has {n_deps} upstream dependency(ies) and "
                f"{n_dependents} downstream dependent(s) in the dependency graph."
            )

    # --- Historical recurrence signal (Phase 9, §6.4) -----------------------
    recurrence_count = _count_prior_incidents(
        db, investigation.workspace_id, context.incident.service_name,
    )
    recurrence_detail = ""
    if recurrence_count > 2:
        recurrence_detail = (
            f" Service has {recurrence_count} prior incidents (recurrence pattern)."
        )

    # --- Correlation: always run — determining relatedness (incl. "none found")
    # is itself a useful, cheap analytical result (FR-16). -------------------
    cand = len(context.candidate_incidents)
    corr_reason = (
        f"Scan {cand} candidate incident(s) for duplicates, correlated failures, and "
        "dependency cascades (time, fingerprint, trace, dependency signals)."
        + dep_detail
    )
    selected.append({"agent_type": AGENT_CORRELATION, "reason": corr_reason})
    to_enqueue.append((AGENT_CORRELATION, corr_reason))

    # --- Repository Intelligence: only when a repo is mapped and retrievable --
    repo_plan = resolve_repo_retrieval(context.repo_full_name, context)
    if context.incident.service_registered and context.repo_full_name and repo_plan.available:
        selected.append({"agent_type": AGENT_REPOSITORY, "reason": repo_plan.reason})
        to_enqueue.append((AGENT_REPOSITORY, repo_plan.reason))
    else:
        skipped.append({"agent_type": AGENT_REPOSITORY, "reason": repo_plan.reason})

    # --- Historical Intelligence: when the knowledge base has approved records
    # or when recurrence patterns suggest historical context is valuable (Phase 9).
    knowledge_plan = resolve_knowledge_retrieval(db, investigation.workspace_id)
    if knowledge_plan.available:
        hist_reason = (
            f"Knowledge base has {knowledge_plan.record_count} approved record(s); "
            "retrieving similar historical incidents (FR-21)."
            + recurrence_detail
        )
        selected.append({"agent_type": AGENT_HISTORICAL, "reason": hist_reason})
        to_enqueue.append((AGENT_HISTORICAL, hist_reason))
    elif recurrence_count > 2:
        hist_reason = (
            f"No approved knowledge records, but service has {recurrence_count} "
            "prior incidents (recurrence pattern); running historical analysis "
            "for pattern detection (Phase 9 refinement, §6.4)."
        )
        selected.append({"agent_type": AGENT_HISTORICAL, "reason": hist_reason})
        to_enqueue.append((AGENT_HISTORICAL, hist_reason))
    else:
        skipped.append(
            {"agent_type": AGENT_HISTORICAL, "reason": knowledge_plan.reason}
        )

    enqueued: list[AgentTask] = []
    for agent_type, reason in to_enqueue:
        try:
            enqueued.append(
                enqueue_agent_task(
                    db,
                    investigation,
                    agent_type=agent_type,
                    delegation_reason=reason,
                    input_data={"incident_id": str(investigation.incident_id)},
                    parent_task_id=triage_task.id,
                )
            )
        except DelegationRejected as exc:
            logger.info("Specialist delegation skipped: %s", exc)

    _record_plan_decisions(investigation, selected=selected, skipped=skipped)
    record_audit(
        db,
        workspace_id=investigation.workspace_id,
        actor_kind=ACTOR_ORCHESTRATOR,
        actor_label="Investigation Orchestrator",
        operation="investigation.delegated",
        target_type="investigation",
        target_id=investigation.id,
        correlation_id=investigation.id,
        metadata={
            "wave": "specialists",
            "selected": [s["agent_type"] for s in selected],
            "skipped": [s["agent_type"] for s in skipped],
        },
        message="Specialists selected from triage output (FR-10).",
    )
    db.commit()
    return enqueued


def _maybe_delegate_rca(
    db: Session, investigation: Investigation, task: AgentTask
) -> list[AgentTask]:
    """Delegate RCA once wave-1 specialists are all terminal (§6.4)."""
    if _existing_task(db, investigation.id, AGENT_RCA) is not None:
        return []  # already delegated

    # Every wave-1 specialist task that exists must be terminal before RCA runs.
    specialist_tasks = db.scalars(
        select(AgentTask).where(
            AgentTask.investigation_id == investigation.id,
            AgentTask.agent_type.in_(WAVE1_SPECIALISTS),
        )
    ).all()
    if any(t.status not in TERMINAL_TASK_STATUSES for t in specialist_tasks):
        return []

    triage = _existing_task(db, investigation.id, AGENT_TRIAGE)
    reason = (
        "Synthesize ranked competing hypotheses from triage, correlation, and "
        "repository evidence (FR-23/24)."
    )
    try:
        rca_task = enqueue_agent_task(
            db,
            investigation,
            agent_type=AGENT_RCA,
            delegation_reason=reason,
            input_data={"incident_id": str(investigation.incident_id)},
            parent_task_id=triage.id if triage else None,
        )
    except DelegationRejected as exc:
        logger.info("RCA delegation skipped: %s", exc)
        return []

    _record_plan_decisions(
        investigation,
        selected=[{"agent_type": AGENT_RCA, "reason": reason}],
        skipped=[],
    )
    record_audit(
        db,
        workspace_id=investigation.workspace_id,
        actor_kind=ACTOR_ORCHESTRATOR,
        actor_label="Investigation Orchestrator",
        operation="investigation.delegated",
        target_type="investigation",
        target_id=investigation.id,
        correlation_id=investigation.id,
        metadata={"wave": "rca", "selected": [AGENT_RCA]},
        message="RCA delegated after specialist evidence gathered.",
    )
    db.commit()
    return [rca_task]


def _delegate_remediation(
    db: Session, investigation: Investigation, rca_task: AgentTask
) -> list[AgentTask]:
    """Delegate Remediation after RCA completes (FR-26, §6.4)."""
    if _existing_task(db, investigation.id, AGENT_REMEDIATION) is not None:
        return []

    reason = (
        "Propose actionable remediation based on RCA hypotheses, correlation, "
        "and change analysis (FR-26)."
    )
    try:
        task = enqueue_agent_task(
            db,
            investigation,
            agent_type=AGENT_REMEDIATION,
            delegation_reason=reason,
            input_data={"incident_id": str(investigation.incident_id)},
            parent_task_id=rca_task.id,
        )
    except DelegationRejected as exc:
        logger.info("Remediation delegation skipped: %s", exc)
        return []

    _record_plan_decisions(
        investigation,
        selected=[{"agent_type": AGENT_REMEDIATION, "reason": reason}],
        skipped=[],
    )
    record_audit(
        db,
        workspace_id=investigation.workspace_id,
        actor_kind=ACTOR_ORCHESTRATOR,
        actor_label="Investigation Orchestrator",
        operation="investigation.delegated",
        target_type="investigation",
        target_id=investigation.id,
        correlation_id=investigation.id,
        metadata={"wave": "remediation", "selected": [AGENT_REMEDIATION]},
        message="Remediation delegated after RCA hypotheses.",
    )
    db.commit()
    return [task]


def _delegate_reporting(
    db: Session, investigation: Investigation, remediation_task: AgentTask
) -> list[AgentTask]:
    """Delegate Reporting after Remediation completes (FR-29, §6.4)."""
    if _existing_task(db, investigation.id, AGENT_REPORTING) is not None:
        return []

    reason = (
        "Generate structured investigation report and postmortem draft (FR-29)."
    )
    try:
        task = enqueue_agent_task(
            db,
            investigation,
            agent_type=AGENT_REPORTING,
            delegation_reason=reason,
            input_data={"incident_id": str(investigation.incident_id)},
            parent_task_id=remediation_task.id,
        )
    except DelegationRejected as exc:
        logger.info("Reporting delegation skipped: %s", exc)
        return []

    _record_plan_decisions(
        investigation,
        selected=[{"agent_type": AGENT_REPORTING, "reason": reason}],
        skipped=[],
    )
    record_audit(
        db,
        workspace_id=investigation.workspace_id,
        actor_kind=ACTOR_ORCHESTRATOR,
        actor_label="Investigation Orchestrator",
        operation="investigation.delegated",
        target_type="investigation",
        target_id=investigation.id,
        correlation_id=investigation.id,
        metadata={"wave": "reporting", "selected": [AGENT_REPORTING]},
        message="Reporting delegated after remediation.",
    )
    db.commit()
    return [task]


def _trigger_risk_calculation(db: Session, investigation: Investigation) -> None:
    """Calculate risk after triage and whenever impact changes (§4.7).

    Each calculation is a new row — the prior assessment is retained in history.
    Errors are logged but never block the investigation flow.
    """
    try:
        incident = db.get(Incident, investigation.incident_id)
        if incident is not None:
            _calculate_risk(
                db, incident, investigation_id=investigation.id, commit=False,
            )
    except Exception:  # noqa: BLE001
        logger.exception(
            "Risk calculation failed for investigation %s; continuing.",
            investigation.id,
        )


def _has_runnable_tasks(db: Session, investigation_id: uuid.UUID) -> bool:
    count = db.scalar(
        select(func.count())
        .select_from(AgentTask)
        .where(
            AgentTask.investigation_id == investigation_id,
            AgentTask.status.in_(RUNNABLE_TASK_STATUSES),
        )
    )
    return bool(count)


def maybe_finalize(db: Session, investigation: Investigation) -> bool:
    """Finalize the run if no runnable tasks remain (§6.5). Returns True if final.

    Reconciles outcomes deterministically: all-succeeded → ``Completed``; a mix of
    succeeded and failed → ``Partially Completed``; nothing succeeded but something
    failed → ``Failed``. A ``Failed`` run preserves incident data — finalization
    never mutates the incident or its events (§6.5).
    """
    if investigation.status in TERMINAL_INVESTIGATION_STATUSES:
        return True
    if investigation.status != INV_RUNNING:
        return False
    if _has_runnable_tasks(db, investigation.id):
        return False

    counts = dict(
        db.execute(
            select(AgentTask.status, func.count())
            .where(AgentTask.investigation_id == investigation.id)
            .group_by(AgentTask.status)
        ).all()
    )
    succeeded = counts.get(TASK_SUCCEEDED, 0)
    failed = counts.get(TASK_FAILED, 0)

    if failed and succeeded:
        target = INV_PARTIALLY_COMPLETED
    elif failed and not succeeded:
        target = INV_FAILED
    else:
        target = INV_COMPLETED

    transition_investigation(investigation, target)
    investigation.completed_at = func.now()
    investigation.final_summary = _compose_summary(db, investigation, counts)

    # Recalculate risk with updated evidence (§4.7: "whenever material impact
    # information changes"). Retains the prior assessment in history.
    _trigger_risk_calculation(db, investigation)

    record_audit(
        db,
        workspace_id=investigation.workspace_id,
        actor_kind=ACTOR_ORCHESTRATOR,
        actor_label="Investigation Orchestrator",
        operation="investigation.finalized",
        target_type="investigation",
        target_id=investigation.id,
        correlation_id=investigation.id,
        metadata={"outcome": target, "task_counts": counts},
        message=f"Investigation finalized as {target}.",
    )
    db.commit()
    db.refresh(investigation)
    return True


def _succeeded_output(
    db: Session, investigation_id: uuid.UUID, agent_type: str
) -> dict | None:
    task = db.scalar(
        select(AgentTask).where(
            AgentTask.investigation_id == investigation_id,
            AgentTask.agent_type == agent_type,
            AgentTask.status == TASK_SUCCEEDED,
        )
    )
    return task.output_data if task else None


def _compose_summary(
    db: Session, investigation: Investigation, counts: dict[str, int]
) -> str:
    """A short, deterministic final summary (§6.6). Full report arrives in Phase 7."""
    parts = [
        f"Run #{investigation.run_number}: "
        + ", ".join(f"{n} {status}" for status, n in sorted(counts.items()))
        + "."
    ]
    triage = _succeeded_output(db, investigation.id, AGENT_TRIAGE)
    if triage:
        parts.append(
            f"Triage classified the incident as '{triage.get('classification')}' and "
            f"recommended severity '{triage.get('severity_recommendation')}'."
        )
    correlation = _succeeded_output(db, investigation.id, AGENT_CORRELATION)
    if correlation:
        n = correlation.get("related_count", 0)
        parts.append(
            f"Correlation found {n} related incident(s)"
            + (" including a dependency cascade." if correlation.get("cascade_detected") else ".")
        )
    repository = _succeeded_output(db, investigation.id, AGENT_REPOSITORY)
    if repository and repository.get("relevant_change_count"):
        parts.append(
            f"Repository intelligence flagged {repository['relevant_change_count']} "
            "potentially relevant change(s) (not proof of cause)."
        )
    historical = _succeeded_output(db, investigation.id, AGENT_HISTORICAL)
    if historical and historical.get("match_count"):
        n = historical["match_count"]
        top = historical.get("top_match_title", "")
        parts.append(
            f"Historical intelligence found {n} similar past incident(s)"
            + (f"; top match: '{top}'." if top else ".")
        )
    rca = _succeeded_output(db, investigation.id, AGENT_RCA)
    if rca and rca.get("top_hypothesis"):
        parts.append(f"Leading hypothesis: {rca['top_hypothesis']}")

    remediation = _succeeded_output(db, investigation.id, AGENT_REMEDIATION)
    if remediation and remediation.get("recommendation_count"):
        n = remediation["recommendation_count"]
        parts.append(f"Remediation produced {n} recommendation(s).")
        if remediation.get("has_github_issue_recommendation"):
            parts.append("A GitHub issue is recommended (pending approval).")

    reporting = _succeeded_output(db, investigation.id, AGENT_REPORTING)
    if reporting:
        parts.append(
            f"Report: {'postmortem' if reporting.get('is_postmortem') else 'investigation report'} generated."
        )

    # Include the latest risk score if available (§6.6).
    from app.risk.service import get_latest_assessment
    risk = get_latest_assessment(db, investigation.incident_id)
    if risk:
        parts.append(
            f"Risk: {risk.score}/100 ({risk.effective_priority})."
        )

    return " ".join(parts)
