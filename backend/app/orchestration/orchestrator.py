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
    AgentTask,
    Investigation,
    VALID_AGENT_TYPES,
)
from app.orchestration.audit import record_audit
from app.orchestration.states import transition_investigation
from app.logging_config import get_logger

logger = get_logger("incidentiq.orchestrator")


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
    """Record which agents are selected vs. deferred and why (§6.4)."""
    selected = [
        {"agent_type": AGENT_TRIAGE, "reason": "Initial classification for every new incident."}
    ]
    deferred = [
        {
            "agent_type": agent,
            "reason": (
                "Selected dynamically from triage output and available integrations "
                "in Phase 4 (FR-10)."
            ),
        }
        for agent in VALID_AGENT_TYPES
        if agent != AGENT_TRIAGE
    ]
    return {
        "strategy": "phase3-triage-only",
        "selected": selected,
        "deferred": deferred,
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
            "deferred": [d["agent_type"] for d in plan["deferred"]],
        },
        message="Investigation planned; Triage delegated.",
    )
    db.commit()
    db.refresh(investigation)
    return [task]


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


def _compose_summary(
    db: Session, investigation: Investigation, counts: dict[str, int]
) -> str:
    """A short, deterministic final summary (§6.6). Full report arrives in Phase 7."""
    triage = db.scalar(
        select(AgentTask).where(
            AgentTask.investigation_id == investigation.id,
            AgentTask.agent_type == AGENT_TRIAGE,
            AgentTask.status == TASK_SUCCEEDED,
        )
    )
    parts = [
        f"Run #{investigation.run_number}: "
        + ", ".join(f"{n} {status}" for status, n in sorted(counts.items()))
        + "."
    ]
    if triage and triage.output_data:
        out = triage.output_data
        parts.append(
            f"Triage classified the incident as '{out.get('classification')}' and "
            f"recommended severity '{out.get('severity_recommendation')}'."
        )
    return " ".join(parts)
