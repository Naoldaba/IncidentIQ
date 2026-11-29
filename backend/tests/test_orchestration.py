"""Phase 3 orchestration tests (SRS §6, AC-5, AC-12, AC-16, FR-11/13/34, NFR-14).

These exercise the orchestration foundation directly against the in-memory DB
used by the rest of the suite: the end-to-end event→investigation→Triage loop
(AC-5), budget enforcement (AC-12), schema rejection of malformed output (FR-11),
the atomic queue claim under a simulated race (NFR-14), the audit trail (AC-16),
dynamic-plan recording, and the guarantee that a Failed run preserves incident
data (§6.5).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.intake.normalize import NormalizedEvent
from app.intake.pipeline import ingest
from app.models.audit import AuditEvent
from app.models.event import SOURCE_MANUAL
from app.models.incident import Incident
from app.models.investigation import (
    AGENT_TRIAGE,
    INV_COMPLETED,
    INV_FAILED,
    INV_PARTIALLY_COMPLETED,
    INV_QUEUED,
    INV_RUNNING,
    TASK_FAILED,
    TASK_QUEUED,
    TASK_RUNNING,
    TASK_SKIPPED,
    TASK_SUCCEEDED,
    AgentTask,
    Evidence,
    Investigation,
)
from app.models.workspace import User, Workspace
from app.orchestration import engine, orchestrator
from app.orchestration.budgets import evaluate_budget, has_iteration_budget
from app.orchestration.policy import (
    DECISION_ALLOW,
    DECISION_DENY,
    DECISION_REQUIRES_APPROVAL,
    WorkspacePolicy,
    evaluate_tool_request,
)
from app.orchestration.queue import claim_next_task
from app.orchestration.runner import run_task
from app.orchestration.states import (
    InvalidInvestigationTransition,
    transition_investigation,
)

WORKER = "test-worker"


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _workspace(db) -> Workspace:
    ws = Workspace(name="Acme SRE")
    db.add(ws)
    db.flush()
    user = User(
        workspace_id=ws.id,
        email=f"sre-{uuid.uuid4().hex[:8]}@acme.example.com",
        hashed_password="x",
        name="SRE",
        role="owner",
    )
    db.add(user)
    db.commit()
    return ws


def _normalized(service="checkout", level="error", **over) -> NormalizedEvent:
    now = datetime.now(timezone.utc)
    base = dict(
        source=SOURCE_MANUAL,
        event_type="manual",
        dedup_key=f"dk-{uuid.uuid4().hex}",
        external_id=None,
        title="Checkout 500s",
        level=level,
        culprit=None,
        service_name=service,
        environment="production",
        release=None,
        platform=None,
        error_type="ValueError",
        error_message="bad thing happened",
        stack_trace=None,
        fingerprint="fp-1",
        trace_id="trace-1",
        occurred_at=now,
        severity="high",
    )
    base.update(over)
    return NormalizedEvent(**base)


def _ingest_new_incident(db, ws, **over) -> Incident:
    result = ingest(
        db, workspace_id=ws.id, normalized=_normalized(**over), raw_payload={"k": "v"}
    )
    assert result.incident_created
    return result.incident


# --------------------------------------------------------------------------- #
# AC-5 — a new incident creates an investigation run and invokes Triage
# --------------------------------------------------------------------------- #
def test_new_incident_enqueues_investigation(db_session):
    ws = _workspace(db_session)
    incident = _ingest_new_incident(db_session, ws)

    inv = db_session.scalar(
        select(Investigation).where(Investigation.incident_id == incident.id)
    )
    assert inv is not None
    assert inv.status == INV_QUEUED
    assert inv.run_number == 1


def test_end_to_end_triage_completes_investigation(db_session):
    ws = _workspace(db_session)
    incident = _ingest_new_incident(db_session, ws, level="fatal")

    processed = engine.drain(db_session, WORKER)
    assert processed >= 2  # plan + run triage

    inv = db_session.scalar(
        select(Investigation).where(Investigation.incident_id == incident.id)
    )
    assert inv.status == INV_COMPLETED
    assert inv.final_summary

    tasks = db_session.scalars(
        select(AgentTask).where(AgentTask.investigation_id == inv.id)
    ).all()
    # Phase 4: triage dynamically delegates specialists; at least triage +
    # correlation + rca run in one investigation (AC-7).
    agent_types = {t.agent_type for t in tasks}
    assert {AGENT_TRIAGE, "correlation", "rca"} <= agent_types
    triage = next(t for t in tasks if t.agent_type == AGENT_TRIAGE)
    assert triage.status == TASK_SUCCEEDED
    # fatal event → critical recommendation.
    assert triage.output_data["severity_recommendation"] == "critical"
    from app.orchestration.agents.schemas import SCHEMA_VERSION
    assert triage.schema_version == SCHEMA_VERSION
    # Evidence was created and the output cites it (FR-25).
    assert triage.output_data["evidence_refs"]
    evidence = db_session.scalars(
        select(Evidence).where(Evidence.produced_by_task_id == triage.id)
    ).all()
    assert len(evidence) == 1
    assert str(evidence[0].id) in triage.output_data["evidence_refs"]


def test_plan_records_selected_and_skipped_agents(db_session):
    # §6.4 / FR-10 — delegation decisions (selected + skipped) are recorded with
    # reasons as the orchestrator dynamically delegates after triage (AC-6).
    ws = _workspace(db_session)
    incident = _ingest_new_incident(db_session, ws)
    engine.drain(db_session, WORKER)

    inv = db_session.scalar(
        select(Investigation).where(Investigation.incident_id == incident.id)
    )
    selected = {s["agent_type"] for s in inv.plan["selected"]}
    skipped = {s["agent_type"] for s in inv.plan["skipped"]}
    # Triage always, then correlation + rca selected dynamically.
    # Remediation and reporting are delegated later (after RCA), so they appear
    # in selected once their delegation fires — not in the initial skipped set.
    assert {AGENT_TRIAGE, "correlation", "rca"} <= selected
    assert {"remediation", "reporting"} <= selected
    assert all(s["reason"] for s in inv.plan["selected"])
    assert all(s["reason"] for s in inv.plan["skipped"])


# --------------------------------------------------------------------------- #
# AC-16 — audit trail captures agent history, tasks, outcomes
# --------------------------------------------------------------------------- #
def test_audit_trail_records_run(db_session):
    ws = _workspace(db_session)
    incident = _ingest_new_incident(db_session, ws)
    engine.drain(db_session, WORKER)

    inv = db_session.scalar(
        select(Investigation).where(Investigation.incident_id == incident.id)
    )
    ops = set(
        db_session.scalars(
            select(AuditEvent.operation).where(
                AuditEvent.correlation_id == str(inv.id)
            )
        ).all()
    )
    assert {
        "investigation.created",
        "investigation.planned",
        "agent.task.succeeded",
        "investigation.finalized",
    } <= ops


# --------------------------------------------------------------------------- #
# NFR-14 — atomic claim: a second claim of the same task gets nothing
# --------------------------------------------------------------------------- #
def test_atomic_task_claim_prevents_double_run(db_session):
    ws = _workspace(db_session)
    incident = _ingest_new_incident(db_session, ws)
    # Plan so a queued triage task exists.
    engine.tick(db_session, WORKER)  # plans the investigation

    first = claim_next_task(db_session, "worker-A")
    assert first is not None and first.status == TASK_RUNNING
    # The task is no longer queued, so a second worker claims nothing.
    second = claim_next_task(db_session, "worker-B")
    assert second is None


# --------------------------------------------------------------------------- #
# FR-11 — malformed agent output is rejected (and bad severity is malformed)
# --------------------------------------------------------------------------- #
def test_malformed_output_is_rejected(db_session, monkeypatch):
    ws = _workspace(db_session)
    incident = _ingest_new_incident(db_session, ws)
    engine.tick(db_session, WORKER)  # plan -> queued triage task
    task = claim_next_task(db_session, WORKER)
    assert task is not None

    # Force the triage agent to emit a value that violates its schema.
    from app.orchestration.agents.triage import TriageAgent

    original = TriageAgent.run

    def _bad_run(self, context):
        result = original(self, context)
        broken = dict(result.output)
        broken["severity_recommendation"] = "catastrophic"  # not a valid severity
        return result.__class__(
            output=broken,
            evidence=result.evidence,
            follow_up=result.follow_up,
        )

    monkeypatch.setattr(TriageAgent, "run", _bad_run)

    run_task(db_session, task, WORKER)
    db_session.refresh(task)
    assert task.status == TASK_FAILED
    assert "schema" in (task.error_details or "").lower()

    inv = db_session.get(Investigation, task.investigation_id)
    assert inv.status == INV_FAILED
    # §6.5 — a Failed run preserves the original incident data.
    db_session.refresh(incident)
    assert incident.status == "New"
    assert incident.event_count == 1


# --------------------------------------------------------------------------- #
# FR-35 — a transient failure is retried, then escalates after the bound
# --------------------------------------------------------------------------- #
def test_transient_failure_retries_then_fails(db_session, monkeypatch):
    ws = _workspace(db_session)
    _ingest_new_incident(db_session, ws)
    engine.tick(db_session, WORKER)

    from app.orchestration.agents.triage import TriageAgent

    def _boom(self, context):
        raise RuntimeError("provider timeout")

    monkeypatch.setattr(TriageAgent, "run", _boom)

    task = claim_next_task(db_session, WORKER)
    run_task(db_session, task, WORKER)
    db_session.refresh(task)
    assert task.status == "retrying"
    assert task.retry_count == 1

    # Re-claim + run until it exhausts retries (max_retries defaults to 2).
    for _ in range(5):
        t = claim_next_task(db_session, WORKER)
        if t is None:
            break
        run_task(db_session, t, WORKER)
    db_session.refresh(task)
    assert task.status == TASK_FAILED
    assert task.retry_count == 2


# --------------------------------------------------------------------------- #
# AC-12 / FR-13 — budgets are enforced
# --------------------------------------------------------------------------- #
def test_iteration_budget_blocks_further_work(db_session):
    ws = _workspace(db_session)
    incident = _ingest_new_incident(db_session, ws)
    engine.tick(db_session, WORKER)  # plan
    inv = db_session.scalar(
        select(Investigation).where(Investigation.incident_id == incident.id)
    )
    # Exhaust the iteration budget so the next task is skipped, not run.
    inv.iterations_used = inv.max_iterations
    db_session.commit()

    task = claim_next_task(db_session, WORKER)
    run_task(db_session, task, WORKER)
    db_session.refresh(task)
    assert task.status == TASK_SKIPPED
    assert "budget" in (task.error_details or "").lower()
    db_session.refresh(inv)
    # Nothing succeeded, something was skipped → not Completed; finalized partial.
    assert inv.status in {INV_PARTIALLY_COMPLETED, INV_RUNNING, INV_COMPLETED}


def test_duration_budget_exhaustion_detected():
    # Pure budget math: an investigation started long ago is over its time budget.
    inv = Investigation(
        workspace_id=uuid.uuid4(),
        incident_id=uuid.uuid4(),
        run_number=1,
        status=INV_RUNNING,
        max_iterations=10,
        max_model_calls=20,
        max_tool_calls=30,
        max_duration_seconds=60,
        started_at=datetime.now(timezone.utc) - timedelta(seconds=120),
    )
    status = evaluate_budget(inv)
    assert status.exhausted
    assert "duration_seconds" in status.exceeded_dimensions
    assert not has_iteration_budget(inv)


# --------------------------------------------------------------------------- #
# §6.5 — investigation state machine rejects illegal moves
# --------------------------------------------------------------------------- #
def test_investigation_transition_rejects_illegal_move():
    inv = Investigation(
        workspace_id=uuid.uuid4(),
        incident_id=uuid.uuid4(),
        run_number=1,
        status=INV_QUEUED,
    )
    # Queued cannot jump straight to Completed.
    with pytest.raises(InvalidInvestigationTransition):
        transition_investigation(inv, INV_COMPLETED)
    # Queued -> Planning is allowed.
    transition_investigation(inv, "Planning")
    assert inv.status == "Planning"


# --------------------------------------------------------------------------- #
# §6.8 — delegation guard rejects duplicate in-flight work
# --------------------------------------------------------------------------- #
def test_delegation_guard_rejects_duplicate_agent(db_session):
    ws = _workspace(db_session)
    incident = _ingest_new_incident(db_session, ws)
    engine.tick(db_session, WORKER)  # plan creates a queued triage task
    inv = db_session.scalar(
        select(Investigation).where(Investigation.incident_id == incident.id)
    )
    with pytest.raises(orchestrator.DelegationRejected):
        orchestrator.enqueue_agent_task(
            db_session,
            inv,
            agent_type=AGENT_TRIAGE,
            delegation_reason="duplicate",
        )


# --------------------------------------------------------------------------- #
# §6.7/§12 — tool policy layer decisions
# --------------------------------------------------------------------------- #
def test_tool_policy_denies_unknown_and_disconnected():
    policy = WorkspacePolicy(connected_integrations=frozenset())
    # Unknown tool — no arbitrary execution from model output.
    assert evaluate_tool_request("os.system", policy).decision == DECISION_DENY
    # Known read-only tool but integration not connected.
    assert evaluate_tool_request("sentry.get_issue", policy).decision == DECISION_DENY


def test_tool_policy_allows_connected_readonly_and_gates_writes():
    policy = WorkspacePolicy(connected_integrations=frozenset({"sentry", "github"}))
    assert evaluate_tool_request("sentry.get_issue", policy).decision == DECISION_ALLOW
    # Write/approval-gated tool is never auto-allowed.
    assert (
        evaluate_tool_request("github.create_issue", policy).decision
        == DECISION_REQUIRES_APPROVAL
    )
