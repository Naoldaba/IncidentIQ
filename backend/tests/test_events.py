"""Manual event submission tests (FR-03, FR-38, §4.3, AC-2)."""

from __future__ import annotations

from tests.conftest import auth_header, load_fixture, register


def _submit(client, token, **overrides):
    payload = load_fixture("manual/manual_event.example.json")
    payload.update(overrides)
    return client.post("/api/events", json=payload, headers=auth_header(token))


def test_manual_event_creates_incident_via_shared_pipeline(client):
    # AC-2: manual incident creation remains available and reuses the pipeline.
    token = register(client, email="ev1@acme.example.com")
    resp = _submit(client, token)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["incident_created"] is True
    assert body["incident_severity"] == "high"  # level "error"

    incidents = client.get("/api/incidents", headers=auth_header(token)).json()
    assert len(incidents) == 1
    assert incidents[0]["origin"] == "manual"
    assert incidents[0]["service_name"] == "checkout-api"


def test_manual_event_requires_auth(client):
    resp = client.post("/api/events", json={"title": "x", "service": "y"})
    assert resp.status_code == 401


def test_manual_event_requires_title_and_service(client):
    token = register(client, email="ev2@acme.example.com")
    resp = client.post(
        "/api/events", json={"title": "", "service": "svc"}, headers=auth_header(token)
    )
    assert resp.status_code == 422


def test_manual_event_redacts_secrets_before_storage(client):
    # §9.2: secret-looking values are redacted in the stored, returned event.
    token = register(client, email="ev3@acme.example.com")
    resp = _submit(
        client,
        token,
        error_message="failed with password=hunter2 on connect",
    )
    event_id = None
    detail = client.get(
        f"/api/incidents/{resp.json()['incident_id']}", headers=auth_header(token)
    ).json()
    event_id = detail["events"][0]["id"]
    event = client.get(f"/api/events/{event_id}", headers=auth_header(token)).json()
    assert "hunter2" not in event["error_message"]
    assert "[REDACTED]" in event["error_message"]


def test_manual_event_idempotent_with_dedup_key(client):
    # FR-06: an explicit dedup key makes a repeated submission a no-op.
    token = register(client, email="ev4@acme.example.com")
    first = _submit(client, token, dedup_key="ticket-123").json()
    second = _submit(client, token, dedup_key="ticket-123").json()
    assert second["deduplicated"] is True
    assert second["event_id"] == first["event_id"]
    assert len(client.get("/api/incidents", headers=auth_header(token)).json()) == 1


def test_manual_events_without_dedup_key_are_distinct(client):
    token = register(client, email="ev5@acme.example.com")
    # Different occurred_at keeps the content hash distinct.
    a = _submit(client, token, occurred_at="2026-11-26T14:45:00Z").json()
    b = _submit(client, token, occurred_at="2026-11-26T15:00:00Z").json()
    assert a["event_id"] != b["event_id"]
