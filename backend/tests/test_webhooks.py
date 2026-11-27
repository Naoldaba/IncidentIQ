"""Sentry webhook intake tests (FR-03/04/06/18, AC-2, AC-3, AC-4, NFR-02)."""

from __future__ import annotations

import copy
import json

from app.intake.signatures import compute_signature
from tests.conftest import auth_header, load_fixture, register, workspace_id


def _post_webhook(client, ws_id, payload, *, secret=None, signature=None, raw=None):
    body = raw if raw is not None else json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if signature is not None:
        headers["Sentry-Hook-Signature"] = signature
    elif secret is not None:
        headers["Sentry-Hook-Signature"] = compute_signature(secret, body)
    return client.post(f"/api/webhooks/sentry/{ws_id}", content=body, headers=headers)


def test_valid_signed_webhook_accepted_persisted_and_displayed(client, sentry_secret):
    # AC-2: a valid Sentry webhook is authenticated, accepted, persisted, displayed.
    token = register(client, email="wh1@acme.example.com")
    ws = workspace_id(client, token)
    payload = load_fixture("sentry/issue_alert.example.json")

    resp = _post_webhook(client, ws, payload, secret=sentry_secret)
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["incident_created"] is True
    assert body["deduplicated"] is False

    # Displayed: the incident is listable and its detail carries the event.
    incidents = client.get("/api/incidents", headers=auth_header(token)).json()
    assert len(incidents) == 1
    assert incidents[0]["service_name"] == "checkout-api"

    detail = client.get(
        f"/api/incidents/{body['incident_id']}", headers=auth_header(token)
    ).json()
    assert detail["event_count"] == 1
    assert len(detail["events"]) == 1
    assert detail["events"][0]["event_type"] == "issue_alert"


def test_invalid_signature_rejected(client, sentry_secret):
    # AC-3: invalid signatures are rejected.
    token = register(client, email="wh2@acme.example.com")
    ws = workspace_id(client, token)
    payload = load_fixture("sentry/issue_alert.example.json")

    resp = _post_webhook(client, ws, payload, signature="deadbeef")
    assert resp.status_code == 401
    # Nothing was persisted.
    assert client.get("/api/incidents", headers=auth_header(token)).json() == []


def test_missing_signature_rejected_when_secret_configured(client, sentry_secret):
    token = register(client, email="wh3@acme.example.com")
    ws = workspace_id(client, token)
    payload = load_fixture("sentry/issue_alert.example.json")
    resp = _post_webhook(client, ws, payload)  # no signature header
    assert resp.status_code == 401


def test_malformed_json_rejected_with_useful_error(client, sentry_secret):
    # AC-3: malformed payloads are rejected with useful errors.
    token = register(client, email="wh4@acme.example.com")
    ws = workspace_id(client, token)
    resp = _post_webhook(client, ws, None, secret=sentry_secret, raw=b"{not json")
    assert resp.status_code == 400
    assert "JSON" in resp.json()["detail"]


def test_missing_project_rejected(client, sentry_secret):
    token = register(client, email="wh5@acme.example.com")
    ws = workspace_id(client, token)
    resp = _post_webhook(client, ws, {"event_id": "x", "level": "error"}, secret=sentry_secret)
    assert resp.status_code == 422


def test_unknown_workspace_rejected(client, sentry_secret):
    payload = load_fixture("sentry/issue_alert.example.json")
    resp = _post_webhook(
        client, "00000000-0000-0000-0000-000000000000", payload, secret=sentry_secret
    )
    assert resp.status_code == 404


def test_unsigned_webhook_accepted_when_no_secret(client):
    # Zero-config/mock mode (SRS §8.1): with no secret, unsigned webhooks work so
    # the system is demonstrable from fixtures.
    token = register(client, email="wh6@acme.example.com")
    ws = workspace_id(client, token)
    payload = load_fixture("sentry/error_event.example.json")
    resp = _post_webhook(client, ws, payload)
    assert resp.status_code == 202


def test_idempotent_repeated_delivery_no_duplicates(client, sentry_secret):
    # AC-4: repeated delivery of the same event creates no duplicate records.
    token = register(client, email="wh7@acme.example.com")
    ws = workspace_id(client, token)
    payload = load_fixture("sentry/issue_alert.example.json")

    first = _post_webhook(client, ws, payload, secret=sentry_secret).json()
    second = _post_webhook(client, ws, payload, secret=sentry_secret).json()

    assert second["deduplicated"] is True
    assert second["event_id"] == first["event_id"]
    assert second["incident_id"] == first["incident_id"]

    incidents = client.get("/api/incidents", headers=auth_header(token)).json()
    assert len(incidents) == 1
    assert incidents[0]["event_count"] == 1  # not double-counted


def test_grouping_same_fingerprint_groups_distinct_fingerprint_splits(client, sentry_secret):
    # FR-07: events sharing service+env+fingerprint group into one incident;
    # a different fingerprint opens a new incident.
    token = register(client, email="wh8@acme.example.com")
    ws = workspace_id(client, token)

    base = load_fixture("sentry/issue_alert.example.json")

    # Same fingerprint, different event id -> grouped, count 2.
    second = copy.deepcopy(base)
    second["data"]["event"]["event_id"] = "ffffffffffffffffffffffffffffffff"

    r1 = _post_webhook(client, ws, base, secret=sentry_secret).json()
    r2 = _post_webhook(client, ws, second, secret=sentry_secret).json()
    assert r2["deduplicated"] is False
    assert r2["incident_id"] == r1["incident_id"]
    assert r2["incident_created"] is False

    # Different fingerprint -> new incident.
    third = copy.deepcopy(base)
    third["data"]["event"]["event_id"] = "11111111111111111111111111111111"
    third["data"]["event"]["fingerprint"] = ["something-else"]
    r3 = _post_webhook(client, ws, third, secret=sentry_secret).json()
    assert r3["incident_created"] is True
    assert r3["incident_id"] != r1["incident_id"]

    incidents = client.get("/api/incidents", headers=auth_header(token)).json()
    assert len(incidents) == 2
    grouped = next(i for i in incidents if i["id"] == r1["incident_id"])
    assert grouped["event_count"] == 2


def test_webhook_links_registered_service(client, sentry_secret):
    # When a matching service is registered, the incident is attributed to it.
    token = register(client, email="wh9@acme.example.com")
    ws = workspace_id(client, token)
    svc = client.post(
        "/api/services",
        json={"name": "checkout-api", "environment": "production"},
        headers=auth_header(token),
    ).json()

    payload = load_fixture("sentry/issue_alert.example.json")
    result = _post_webhook(client, ws, payload, secret=sentry_secret).json()
    detail = client.get(
        f"/api/incidents/{result['incident_id']}", headers=auth_header(token)
    ).json()
    assert detail["service_id"] == svc["id"]
