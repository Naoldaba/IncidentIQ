"""Incident list/detail/lifecycle tests (FR-07, FR-08, FR-37, §12)."""

from __future__ import annotations

from tests.conftest import auth_header, register


def _event(client, token, **fields):
    payload = {"title": "err", "service": "svc", "environment": "production", "level": "error"}
    payload.update(fields)
    return client.post("/api/events", json=payload, headers=auth_header(token)).json()


def test_list_filters(client):
    token = register(client, email="inc1@acme.example.com")
    _event(client, token, service="checkout", level="fatal", fingerprint="a", title="Checkout down")
    _event(client, token, service="payments", level="warning", fingerprint="b", title="Slow charge")
    _event(client, token, service="payments", environment="staging", fingerprint="c", title="Staging blip")

    hdr = auth_header(token)
    # All three.
    assert len(client.get("/api/incidents", headers=hdr).json()) == 3
    # By service.
    assert len(client.get("/api/incidents?service=payments", headers=hdr).json()) == 2
    # By environment.
    assert len(client.get("/api/incidents?environment=staging", headers=hdr).json()) == 1
    # By severity (fatal -> critical).
    crit = client.get("/api/incidents?severity=critical", headers=hdr).json()
    assert len(crit) == 1 and crit[0]["service_name"] == "checkout"
    # Free-text on title.
    assert len(client.get("/api/incidents?q=slow", headers=hdr).json()) == 1
    # By status (all New initially).
    assert len(client.get("/api/incidents?status=New", headers=hdr).json()) == 3


def test_detail_has_events_and_timeline(client):
    token = register(client, email="inc2@acme.example.com")
    res = _event(client, token, title="Boom")
    detail = client.get(f"/api/incidents/{res['incident_id']}", headers=auth_header(token)).json()
    assert len(detail["events"]) == 1
    kinds = [t["kind"] for t in detail["timeline"]]
    assert "incident_created" in kinds
    assert "event" in kinds


def test_valid_lifecycle_transitions(client):
    # FR-08: New -> Triaging -> Investigating -> Resolved -> Closed.
    token = register(client, email="inc3@acme.example.com")
    iid = _event(client, token)["incident_id"]
    hdr = auth_header(token)

    for target in ("Triaging", "Investigating", "Resolved", "Closed"):
        resp = client.patch(f"/api/incidents/{iid}/status", json={"status": target}, headers=hdr)
        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == target


def test_invalid_lifecycle_transition_rejected(client):
    # FR-08: New -> Resolved is not a permitted transition.
    token = register(client, email="inc4@acme.example.com")
    iid = _event(client, token)["incident_id"]
    resp = client.patch(
        f"/api/incidents/{iid}/status", json={"status": "Resolved"}, headers=auth_header(token)
    )
    assert resp.status_code == 409


def test_unknown_status_value_rejected(client):
    token = register(client, email="inc5@acme.example.com")
    iid = _event(client, token)["incident_id"]
    resp = client.patch(
        f"/api/incidents/{iid}/status", json={"status": "Bogus"}, headers=auth_header(token)
    )
    assert resp.status_code == 422


def test_severity_override(client):
    # FR-15: an authorized user can override severity.
    token = register(client, email="inc6@acme.example.com")
    iid = _event(client, token, level="warning")["incident_id"]  # starts medium
    resp = client.patch(
        f"/api/incidents/{iid}/severity", json={"severity": "critical"}, headers=auth_header(token)
    )
    assert resp.status_code == 200
    assert resp.json()["severity"] == "critical"


def test_workspace_isolation(client):
    # §12: one workspace cannot see or mutate another's incidents.
    token_a = register(client, email="inc-a@acme.example.com", workspace="A")
    token_b = register(client, email="inc-b@beta.example.com", workspace="B")
    iid = _event(client, token_a)["incident_id"]

    assert client.get(f"/api/incidents/{iid}", headers=auth_header(token_b)).status_code == 404
    assert (
        client.patch(
            f"/api/incidents/{iid}/status",
            json={"status": "Triaging"},
            headers=auth_header(token_b),
        ).status_code
        == 404
    )
    assert client.get("/api/incidents", headers=auth_header(token_b)).json() == []
