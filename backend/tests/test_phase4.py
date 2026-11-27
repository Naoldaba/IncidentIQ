"""Phase 4 — core multi-agent investigation tests (SRS §6, AC-6..AC-11, FR-10/16/19/20/23/24/25).

These drive the full event→orchestrator→specialists loop in-process (via
``engine.drain``) and assert the vertical-slice behaviour: dynamic delegation with
recorded reasons (AC-6), ≥3 specialists collaborating (AC-7), correlation of
seeded related incidents (AC-8), repository change retrieval that is never
presented as proof (AC-9), and ranked competing RCA hypotheses (AC-11), plus
evidence provenance (FR-25).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select

from app.correlation.engine import correlate
from app.intake.normalize import NormalizedEvent
from app.intake.pipeline import ingest
from app.models.event import SOURCE_MANUAL
from app.models.findings import (
    REL_UPSTREAM,
    ChangeReference,
    Hypothesis,
    IncidentRelation,
)
from app.models.incident import Incident
from app.models.investigation import (
    INV_COMPLETED,
    TASK_SKIPPED,
    AgentTask,
    Investigation,
)
from app.models.service import DEP_SOURCE_MANUAL, Service, ServiceDependency
from app.models.workspace import User, Workspace
from app.orchestration import engine
from app.orchestration.context import CandidateIncidentView

WORKER = "test-worker"


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _workspace(db) -> Workspace:
    ws = Workspace(name="Acme SRE")
    db.add(ws)
    db.flush()
    db.add(
        User(
            workspace_id=ws.id,
            email=f"sre-{uuid.uuid4().hex[:8]}@acme.example.com",
            hashed_password="x",
            name="SRE",
            role="owner",
        )
    )
    db.commit()
    return ws


def _service(db, ws, *, name, env="production", repo=None, criticality=None) -> Service:
    svc = Service(
        workspace_id=ws.id,
        name=name,
        environment=env,
        repo_full_name=repo,
        criticality=criticality,
    )
    db.add(svc)
    db.commit()
    return svc


def _normalized(service="checkout", level="error", **over) -> NormalizedEvent:
    now = datetime.now(timezone.utc)
    base = dict(
        source=SOURCE_MANUAL,
        event_type="manual",
        dedup_key=f"dk-{uuid.uuid4().hex}",
        external_id=None,
        title=f"{service} failures",
        level=level,
        culprit=None,
        service_name=service,
        environment="production",
        release=None,
        platform=None,
        error_type="ValueError",
        error_message="bad thing happened",
        stack_trace=None,
        fingerprint=f"fp-{uuid.uuid4().hex[:6]}",
        trace_id="trace-1",
        occurred_at=now,
        severity="high",
    )
    base.update(over)
    return NormalizedEvent(**base)


def _ingest(db, ws, **over) -> Incident:
    return ingest(
        db, workspace_id=ws.id, normalized=_normalized(**over), raw_payload={"k": "v"}
    ).incident


def _investigation_for(db, incident) -> Investigation:
    return db.scalar(
        select(Investigation).where(Investigation.incident_id == incident.id)
    )


# --------------------------------------------------------------------------- #
# AC-6 / FR-10 — dynamic selection records selected AND skipped with reasons
# --------------------------------------------------------------------------- #
def test_delegation_records_selected_and_skipped_with_reasons(db_session):
    ws = _workspace(db_session)
    incident = _ingest(db_session, ws, service="standalone")
    engine.drain(db_session, WORKER)

    inv = _investigation_for(db_session, incident)
    selected = {s["agent_type"]: s["reason"] for s in inv.plan["selected"]}
    skipped = {s["agent_type"]: s["reason"] for s in inv.plan["skipped"]}

    assert "triage" in selected and "correlation" in selected and "rca" in selected
    # No registered service/repo → repository skipped with a concrete reason.
    assert "repository" in skipped and skipped["repository"]
    assert "historical" in skipped
    # Remediation and reporting are now delegated later (after RCA), so they
    # appear in selected, not skipped.
    assert "remediation" in selected and "reporting" in selected
    assert all(selected.values()) and all(skipped.values())


# --------------------------------------------------------------------------- #
# AC-7 — at least three specialist agents contribute to one investigation
# --------------------------------------------------------------------------- #
def test_three_agents_collaborate(db_session):
    ws = _workspace(db_session)
    incident = _ingest(db_session, ws)
    engine.drain(db_session, WORKER)

    inv = _investigation_for(db_session, incident)
    assert inv.status == INV_COMPLETED
    succeeded = {
        t.agent_type
        for t in db_session.scalars(
            select(AgentTask).where(AgentTask.investigation_id == inv.id)
        )
        if t.status == "succeeded"
    }
    assert {"triage", "correlation", "rca"} <= succeeded
    assert len(succeeded) >= 3


def test_rca_runs_after_specialists(db_session):
    # §6.4 — RCA is delegated only after wave-1 specialists finish so it reasons
    # over their evidence (second wave).
    ws = _workspace(db_session)
    incident = _ingest(db_session, ws)
    engine.drain(db_session, WORKER)
    inv = _investigation_for(db_session, incident)
    tasks = {
        t.agent_type: t
        for t in db_session.scalars(
            select(AgentTask).where(AgentTask.investigation_id == inv.id)
        )
    }
    assert tasks["rca"].created_at >= tasks["correlation"].created_at
    # RCA's parent is the triage task (delegation provenance).
    assert tasks["rca"].parent_task_id == tasks["triage"].id


# --------------------------------------------------------------------------- #
# AC-8 — correlation identifies seeded related incidents + rationale (FR-16)
# --------------------------------------------------------------------------- #
def test_correlation_links_seeded_related_incidents(db_session):
    ws = _workspace(db_session)
    # Two incidents on different services sharing a trace id → correlated.
    other = _ingest(db_session, ws, service="payments", trace_id="trace-shared")
    engine.drain(db_session, WORKER)  # finish the first incident's run

    incident = _ingest(db_session, ws, service="checkout", trace_id="trace-shared")
    engine.drain(db_session, WORKER)

    inv = _investigation_for(db_session, incident)
    relations = db_session.scalars(
        select(IncidentRelation).where(IncidentRelation.investigation_id == inv.id)
    ).all()
    assert any(r.related_incident_id == other.id for r in relations)
    rel = next(r for r in relations if r.related_incident_id == other.id)
    assert "shared_trace" in (rel.signals or [])
    assert rel.rationale and "not proof" in rel.rationale.lower()

    corr = next(
        t
        for t in db_session.scalars(
            select(AgentTask).where(AgentTask.investigation_id == inv.id)
        )
        if t.agent_type == "correlation"
    )
    assert corr.output_data["related_count"] >= 1
    # Material finding cites evidence (FR-25).
    assert corr.output_data["evidence_refs"]


def test_correlation_detects_dependency_cascade(db_session):
    ws = _workspace(db_session)
    checkout = _service(db_session, ws, name="checkout")
    payments = _service(db_session, ws, name="payments")
    # checkout depends on payments (edge source→target = "depends on").
    db_session.add(
        ServiceDependency(
            workspace_id=ws.id,
            source_service_id=checkout.id,
            target_service_id=payments.id,
            dependency_type="sync-api",
            source=DEP_SOURCE_MANUAL,
        )
    )
    db_session.commit()

    _ingest(db_session, ws, service="payments")  # upstream incident
    engine.drain(db_session, WORKER)
    incident = _ingest(db_session, ws, service="checkout")  # downstream incident
    engine.drain(db_session, WORKER)

    inv = _investigation_for(db_session, incident)
    relations = db_session.scalars(
        select(IncidentRelation).where(IncidentRelation.investigation_id == inv.id)
    ).all()
    assert any(r.relation_type == REL_UPSTREAM for r in relations)


# --------------------------------------------------------------------------- #
# AC-9 — repository intelligence retrieves changes; never presented as proof
# --------------------------------------------------------------------------- #
def test_repository_intelligence_retrieves_changes_not_proof(db_session):
    ws = _workspace(db_session)
    _service(db_session, ws, name="checkout", repo="example-org/checkout-api")
    incident = _ingest(db_session, ws, service="checkout")
    engine.drain(db_session, WORKER)

    inv = _investigation_for(db_session, incident)
    repo_task = next(
        (
            t
            for t in db_session.scalars(
                select(AgentTask).where(AgentTask.investigation_id == inv.id)
            )
            if t.agent_type == "repository"
        ),
        None,
    )
    assert repo_task is not None and repo_task.status == "succeeded"
    assert repo_task.output_data["retrieval_mode"] == "fixture"
    assert repo_task.output_data["changes_examined"] >= 1
    assert repo_task.output_data["limitations"]

    changes = db_session.scalars(
        select(ChangeReference).where(ChangeReference.investigation_id == inv.id)
    ).all()
    assert changes
    # Correlation is never presented as proof (FR-20, §13.3).
    assert all(c.is_proof is False for c in changes)
    assert all(c.repo_full_name == "example-org/checkout-api" for c in changes)


def test_repository_skipped_without_repo_mapping(db_session):
    ws = _workspace(db_session)
    _service(db_session, ws, name="checkout")  # registered but no repo mapping
    incident = _ingest(db_session, ws, service="checkout")
    engine.drain(db_session, WORKER)

    inv = _investigation_for(db_session, incident)
    skipped = {s["agent_type"] for s in inv.plan["skipped"]}
    assert "repository" in skipped
    # No repository task was created.
    repo_tasks = [
        t
        for t in db_session.scalars(
            select(AgentTask).where(AgentTask.investigation_id == inv.id)
        )
        if t.agent_type == "repository"
    ]
    assert repo_tasks == []


# --------------------------------------------------------------------------- #
# AC-11 — RCA produces multiple ranked hypotheses with evidence mapping
# --------------------------------------------------------------------------- #
def test_rca_produces_ranked_competing_hypotheses(db_session):
    ws = _workspace(db_session)
    _service(db_session, ws, name="checkout", repo="example-org/checkout-api")
    incident = _ingest(db_session, ws, service="checkout")
    engine.drain(db_session, WORKER)

    inv = _investigation_for(db_session, incident)
    hyps = db_session.scalars(
        select(Hypothesis)
        .where(Hypothesis.investigation_id == inv.id)
        .order_by(Hypothesis.rank)
    ).all()
    assert len(hyps) >= 2
    # Distinct, contiguous ranks.
    assert [h.rank for h in hyps] == list(range(1, len(hyps) + 1))
    # Each hypothesis records supporting evidence and missing information (FR-24).
    assert all(h.supporting_evidence for h in hyps)
    assert all(h.missing_information for h in hyps)

    rca = next(
        t
        for t in db_session.scalars(
            select(AgentTask).where(AgentTask.investigation_id == inv.id)
        )
        if t.agent_type == "rca"
    )
    assert rca.output_data["has_competing_hypotheses"] is True
    assert rca.output_data["uncertainty"]
    assert rca.output_data["hypothesis_count"] == len(hyps)


# --------------------------------------------------------------------------- #
# Correlation engine — pure unit coverage (SRS §7.2)
# --------------------------------------------------------------------------- #
def _candidate(**over) -> CandidateIncidentView:
    base = dict(
        id=str(uuid.uuid4()),
        title="Other incident",
        service_name="payments",
        environment="production",
        severity="high",
        status="New",
        fingerprint=None,
        trace_ids=(),
        first_seen_at="2026-11-27T10:00:00+00:00",
        last_seen_at="2026-11-27T10:00:00+00:00",
        event_count=1,
    )
    base.update(over)
    return CandidateIncidentView(**base)


def test_correlation_engine_requires_structural_signal():
    # A pure time overlap with no shared signal is NOT a relation (noise control).
    findings = correlate(
        incident_fingerprint="fp-1",
        incident_trace_ids={"t-1"},
        incident_service="checkout",
        incident_environment="production",
        incident_last_seen="2026-11-27T10:00:00+00:00",
        dependency_services=set(),
        dependent_services=set(),
        candidates=[_candidate(fingerprint="fp-other", trace_ids=())],
    )
    assert findings == []


def test_correlation_engine_shared_fingerprint_same_service_is_duplicate():
    findings = correlate(
        incident_fingerprint="fp-1",
        incident_trace_ids=set(),
        incident_service="checkout",
        incident_environment="production",
        incident_last_seen="2026-11-27T10:00:00+00:00",
        dependency_services=set(),
        dependent_services=set(),
        candidates=[_candidate(service_name="checkout", fingerprint="fp-1")],
    )
    assert len(findings) == 1
    assert findings[0].relation_type == "duplicate"
    assert "shared_fingerprint" in findings[0].signals
