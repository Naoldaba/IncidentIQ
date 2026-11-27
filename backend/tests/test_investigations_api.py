"""Investigation trace + audit API tests (SRS §10, FR-34, AC-16, §12).

The ``client`` and ``db_session`` fixtures share one session, so a test can post an
event through the API, drive the worker loop in-process with ``engine.drain``, and
then read the resulting trace back through the API — the full
event→investigation→trace path a user sees.
"""

from __future__ import annotations

from app.orchestration import engine
from tests.conftest import auth_header, register


def _post_event(client, token, **over):
    payload = {
        "title": "Checkout 500s",
        "service": "checkout",
        "environment": "production",
        "level": "fatal",
    }
    payload.update(over)
    resp = client.post("/api/events", json=payload, headers=auth_header(token))
    assert resp.status_code in (200, 201), resp.text
    return resp.json()


def test_trace_endpoint_exposes_completed_triage(client, db_session):
    token = register(client, email="trace1@acme.example.com")
    intake = _post_event(client, token)
    incident_id = intake["incident_id"]

    # Drive the orchestration loop (the worker would do this asynchronously).
    engine.drain(db_session, "test-worker")

    # List investigations for the incident.
    resp = client.get(
        f"/api/incidents/{incident_id}/investigations", headers=auth_header(token)
    )
    assert resp.status_code == 200, resp.text
    runs = resp.json()
    assert len(runs) == 1
    inv_id = runs[0]["id"]
    assert runs[0]["status"] == "Completed"

    # Full trace.
    resp = client.get(f"/api/investigations/{inv_id}", headers=auth_header(token))
    assert resp.status_code == 200, resp.text
    trace = resp.json()
    assert trace["plan"]["selected"][0]["agent_type"] == "triage"
    # Phase 4: triage dynamically delegates specialists (correlation, rca) that all
    # contribute to the one run (AC-7). Repository is skipped (no repo mapped).
    agent_types = {t["agent_type"] for t in trace["tasks"]}
    assert {"triage", "correlation", "rca"} <= agent_types
    triage = next(t for t in trace["tasks"] if t["agent_type"] == "triage")
    assert triage["status"] == "succeeded"
    assert triage["delegation_reason"]
    assert triage["output_data"]["severity_recommendation"] == "critical"
    # Evidence gathered and exposed (FR-25).
    assert len(trace["evidence"]) >= 1
    # Budget counters are visible/explainable (FR-13, AC-12): one iteration per task.
    assert trace["iterations_used"] == len(trace["tasks"])
    assert trace["max_iterations"] >= 1


def test_trace_and_findings_expose_hypotheses(client, db_session):
    # Phase 4 (§10): the trace and incident-findings endpoints surface ranked
    # hypotheses and related change/correlation findings.
    token = register(client, email="findings@acme.example.com")
    intake = _post_event(client, token)
    incident_id = intake["incident_id"]
    engine.drain(db_session, "test-worker")

    inv_id = client.get(
        f"/api/incidents/{incident_id}/investigations", headers=auth_header(token)
    ).json()[0]["id"]

    trace = client.get(
        f"/api/investigations/{inv_id}", headers=auth_header(token)
    ).json()
    assert len(trace["hypotheses"]) >= 2
    assert trace["hypotheses"][0]["rank"] == 1
    # Facts/hypotheses are distinguishable: each hypothesis carries its evidence map.
    assert "missing_information" in trace["hypotheses"][0]

    findings = client.get(
        f"/api/incidents/{incident_id}/findings", headers=auth_header(token)
    ).json()
    assert len(findings["hypotheses"]) == len(trace["hypotheses"])


def test_audit_endpoint_lists_run_history(client, db_session):
    token = register(client, email="trace2@acme.example.com")
    intake = _post_event(client, token)
    engine.drain(db_session, "test-worker")

    runs = client.get(
        f"/api/incidents/{intake['incident_id']}/investigations",
        headers=auth_header(token),
    ).json()
    inv_id = runs[0]["id"]

    resp = client.get(
        f"/api/investigations/{inv_id}/audit", headers=auth_header(token)
    )
    assert resp.status_code == 200, resp.text
    ops = [row["operation"] for row in resp.json()]
    assert "investigation.created" in ops
    assert "investigation.planned" in ops
    assert "agent.task.succeeded" in ops
    assert "investigation.finalized" in ops


def test_trace_requires_auth(client, db_session):
    token = register(client, email="trace3@acme.example.com")
    intake = _post_event(client, token)
    engine.drain(db_session, "test-worker")
    inv_id = client.get(
        f"/api/incidents/{intake['incident_id']}/investigations",
        headers=auth_header(token),
    ).json()[0]["id"]

    # No bearer token → 401.
    assert client.get(f"/api/investigations/{inv_id}").status_code == 401


def test_trace_workspace_isolation(client, db_session):
    # §12 — another workspace cannot read this investigation.
    token_a = register(client, email="iso-a@acme.example.com", workspace="A")
    token_b = register(client, email="iso-b@beta.example.com", workspace="B")
    intake = _post_event(client, token_a)
    engine.drain(db_session, "test-worker")
    inv_id = client.get(
        f"/api/incidents/{intake['incident_id']}/investigations",
        headers=auth_header(token_a),
    ).json()[0]["id"]

    assert (
        client.get(
            f"/api/investigations/{inv_id}", headers=auth_header(token_b)
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/investigations/{inv_id}/audit", headers=auth_header(token_b)
        ).status_code
        == 404
    )
