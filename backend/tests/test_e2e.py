"""End-to-end tests (Phase 10, SRS §14.1 task 7).

Tests the complete vertical slice: event intake → incident creation →
investigation run → multi-agent collaboration → approval workflow →
resolution. Exercises the full pipeline through the HTTP API.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid

import pytest
from fastapi.testclient import TestClient

from tests.conftest import auth_header, load_fixture, register, workspace_id


class TestEventToInvestigation:
    """AC-2/AC-5: a valid webhook creates an incident and triggers investigation."""

    def test_full_event_to_investigation_pipeline(self, client: TestClient):
        token = register(client, email="e2e@example.com")
        ws_id = workspace_id(client, token)
        headers = auth_header(token)

        # Register a service so the investigation has rich context
        svc = client.post(
            "/api/services",
            headers=headers,
            json={
                "name": "checkout-api",
                "environment": "production",
                "description": "Order processing API",
                "criticality": "high",
            },
        )
        assert svc.status_code == 201

        # Send a Sentry webhook (unsigned — no secret configured)
        payload = load_fixture("sentry/issue_alert.example.json")
        resp = client.post(
            f"/api/webhooks/sentry/{ws_id}",
            content=json.dumps(payload),
            headers={"Content-Type": "application/json"},
        )
        assert resp.status_code == 202
        result = resp.json()
        incident_id = result["incident_id"]
        assert result["incident_created"] is True

        # The incident should exist and have events
        inc = client.get(f"/api/incidents/{incident_id}", headers=headers)
        assert inc.status_code == 200
        inc_data = inc.json()
        assert inc_data["event_count"] >= 1

        # An investigation run should have been created
        inv_list = client.get(
            f"/api/investigations?incident_id={incident_id}", headers=headers,
        )
        assert inv_list.status_code == 200
        investigations = inv_list.json()
        assert len(investigations) >= 1

        # The first investigation should have an audit trail
        inv_id = investigations[0]["id"]
        audit = client.get(f"/api/investigations/{inv_id}/audit", headers=headers)
        assert audit.status_code == 200
        assert len(audit.json()) >= 1

    def test_manual_event_also_triggers_investigation(self, client: TestClient):
        token = register(client, email="manual-e2e@example.com")
        headers = auth_header(token)

        resp = client.post(
            "/api/events",
            headers=headers,
            json={
                "title": "E2E manual test error",
                "service": "test-service",
                "environment": "staging",
                "level": "error",
                "error_type": "ManualTestError",
                "error_message": "triggered from e2e test",
            },
        )
        assert resp.status_code == 201
        incident_id = resp.json()["incident_id"]

        # Incident list should include this one
        incs = client.get("/api/incidents", headers=headers)
        assert incs.status_code == 200
        ids = [i["id"] for i in incs.json()]
        assert incident_id in ids


class TestApprovalWorkflow:
    """AC-15: authorized user can approve/reject GitHub issue creation."""

    def test_propose_approve_reject_lifecycle(self, client: TestClient):
        token = register(client, email="approval-e2e@example.com")
        ws_id = workspace_id(client, token)
        headers = auth_header(token)

        # Create an incident to have something to approve against
        resp = client.post(
            "/api/events",
            headers=headers,
            json={
                "title": "Approval workflow test",
                "service": "approval-svc",
                "level": "high",
            },
        )
        assert resp.status_code == 201
        incident_id = resp.json()["incident_id"]

        # Propose a GitHub issue action
        propose = client.post(
            "/api/actions",
            headers=headers,
            json={
                "incident_id": incident_id,
                "action_type": "github_issue_creation",
                "action_details": {
                    "repo_full_name": "owner/repo",
                    "title": "Test issue",
                    "body": "Test body",
                },
            },
        )
        assert propose.status_code == 201
        action_id = propose.json()["id"]

        # List pending actions
        pending = client.get(
            f"/api/actions?incident_id={incident_id}", headers=headers,
        )
        assert pending.status_code == 200
        assert any(a["id"] == action_id for a in pending.json())

        # Reject the action
        rej = client.post(
            f"/api/actions/{action_id}/reject",
            headers=headers,
            json={"rationale": "Not needed for test"},
        )
        assert rej.status_code == 200
        assert rej.json()["decision"] == "rejected"

        # Cannot approve after rejection
        approve = client.post(
            f"/api/actions/{action_id}/approve",
            headers=headers,
            json={},
        )
        assert approve.status_code in (400, 409, 422)


class TestIncidentLifecycle:
    """AC-2/FR-08: incident lifecycle transitions are validated."""

    def test_full_lifecycle_to_resolved(self, client: TestClient):
        token = register(client, email="lifecycle-e2e@example.com")
        headers = auth_header(token)

        # Create an incident
        resp = client.post(
            "/api/events",
            headers=headers,
            json={
                "title": "Lifecycle test incident",
                "service": "lifecycle-svc",
                "level": "error",
            },
        )
        assert resp.status_code == 201
        incident_id = resp.json()["incident_id"]

        # Walk through valid transitions
        for new_status in ["Triaging", "Investigating", "Open", "Mitigating", "Resolved"]:
            r = client.patch(
                f"/api/incidents/{incident_id}/status",
                headers=headers,
                json={"status": new_status},
            )
            assert r.status_code == 200, f"Transition to {new_status} failed: {r.text}"
            assert r.json()["status"] == new_status


class TestIdempotency:
    """AC-4: repeated delivery creates no duplicate events."""

    def test_duplicate_webhook_no_double_events(self, client: TestClient):
        token = register(client, email="dedup-e2e@example.com")
        ws_id = workspace_id(client, token)

        payload = load_fixture("sentry/error_event.example.json")
        url = f"/api/webhooks/sentry/{ws_id}"
        content = json.dumps(payload)
        content_type = {"Content-Type": "application/json"}

        r1 = client.post(url, content=content, headers=content_type)
        r2 = client.post(url, content=content, headers=content_type)
        assert r1.status_code == 202
        assert r2.status_code == 202
        assert r2.json()["deduplicated"] is True
        assert r1.json()["incident_id"] == r2.json()["incident_id"]


class TestSearchAndFilter:
    """FR-37: incident list supports search/filter."""

    def test_filter_by_service_and_severity(self, client: TestClient):
        token = register(client, email="filter-e2e@example.com")
        headers = auth_header(token)

        # Create two incidents on different services
        for svc in ["svc-alpha", "svc-beta"]:
            client.post(
                "/api/events",
                headers=headers,
                json={"title": f"Error on {svc}", "service": svc, "level": "error"},
            )

        # Filter by service
        r = client.get("/api/incidents?service=svc-alpha", headers=headers)
        assert r.status_code == 200
        assert all(i["service_name"] == "svc-alpha" for i in r.json())

        # Filter by severity
        r = client.get("/api/incidents?severity=high", headers=headers)
        assert r.status_code == 200
        assert all(i["severity"] == "high" for i in r.json())
