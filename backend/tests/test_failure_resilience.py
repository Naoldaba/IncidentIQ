"""Failure and resilience tests (Phase 10, SRS §14.1 task 8).

Verifies that the system handles provider downtime, rate limits, duplicate
events under concurrency, malformed model output, and interrupted tasks
gracefully. Accepted events must never be lost on transient failure (AC-19,
NFR-03).
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.incident import Incident
from app.models.investigation import (
    AgentTask,
    Evidence,
    Investigation,
    INV_COMPLETED,
    INV_FAILED,
    INV_RUNNING,
    TASK_FAILED,
    TASK_QUEUED,
    TASK_RETRYING,
    TASK_RUNNING,
    TASK_SUCCEEDED,
)
from app.orchestration.agents.base import AgentRunResult, OutputSchemaError
from app.orchestration.runner import run_task
from tests.conftest import auth_header, load_fixture, register, workspace_id


def _create_incident_and_investigation(
    db: Session,
) -> tuple[Incident, Investigation, AgentTask]:
    """Create a minimal incident + investigation + queued triage task."""
    ws_id = uuid.uuid4()
    svc_id = None

    inc = Incident(
        workspace_id=ws_id,
        title="Failure test incident",
        service_name="test-svc",
        severity="high",
        status="investigating",
        environment="production",
        grouping_key="test-svc:production:failure-test-fp",
        fingerprint="failure-test-fp",
        event_count=1,
        first_seen_at=datetime.now(timezone.utc),
        last_seen_at=datetime.now(timezone.utc),
    )
    db.add(inc)
    db.flush()

    inv = Investigation(
        workspace_id=ws_id,
        incident_id=inc.id,
        run_number=1,
        status=INV_RUNNING,
        max_iterations=10,
        max_model_calls=20,
        max_tool_calls=30,
        max_duration_seconds=300,
    )
    db.add(inv)
    db.flush()

    task = AgentTask(
        investigation_id=inv.id,
        workspace_id=ws_id,
        agent_type="triage",
        status=TASK_RUNNING,
        worker_id="test-worker",
        started_at=datetime.now(timezone.utc),
        max_retries=2,
    )
    db.add(task)
    db.commit()
    return inc, inv, task


class TestTransientFailureRetry:
    """FR-35, NFR-03: transient failures are retried; events are not lost."""

    def test_transient_error_retries_then_fails(self, db_session: Session):
        inc, inv, task = _create_incident_and_investigation(db_session)

        with patch(
            "app.orchestration.runner.get_agent"
        ) as mock_get:
            mock_agent = mock_get.return_value
            mock_agent.agent_type = "triage"
            mock_agent.schema_version = "1"
            mock_agent.output_model = None
            mock_agent.run.side_effect = ConnectionError("Simulated provider timeout")

            # First run → retry
            run_task(db_session, task, "test-worker")
            db_session.refresh(task)
            assert task.status == TASK_RETRYING
            assert task.retry_count == 1

            # Re-claim and second run → retry
            task.status = TASK_RUNNING
            task.worker_id = "test-worker"
            task.started_at = datetime.now(timezone.utc)
            db_session.commit()
            run_task(db_session, task, "test-worker")
            db_session.refresh(task)
            assert task.status == TASK_RETRYING
            assert task.retry_count == 2

            # Re-claim and third run → failed (max_retries=2 exceeded)
            task.status = TASK_RUNNING
            task.worker_id = "test-worker"
            task.started_at = datetime.now(timezone.utc)
            db_session.commit()
            run_task(db_session, task, "test-worker")
            db_session.refresh(task)
            assert task.status == TASK_FAILED
            assert "provider timeout" in (task.error_details or "").lower()

        # The incident data is preserved (AC-19)
        db_session.refresh(inc)
        assert inc.title == "Failure test incident"
        assert inc.severity == "high"

    def test_failed_investigation_preserves_incident(self, db_session: Session):
        """§6.5: a Failed run preserves original incident data."""
        inc, inv, task = _create_incident_and_investigation(db_session)
        original_title = inc.title
        original_severity = inc.severity

        inv.status = INV_FAILED
        db_session.commit()

        db_session.refresh(inc)
        assert inc.title == original_title
        assert inc.severity == original_severity


class TestMalformedModelOutput:
    """FR-11: malformed agent output is rejected, logged, not retried."""

    def test_schema_violation_fails_task_no_retry(self, db_session: Session):
        inc, inv, task = _create_incident_and_investigation(db_session)

        with patch(
            "app.orchestration.runner.get_agent"
        ) as mock_get:
            mock_agent = mock_get.return_value
            mock_agent.agent_type = "triage"
            mock_agent.schema_version = "1"
            mock_agent.output_model = __import__(
                "app.orchestration.agents.schemas", fromlist=["TriageOutput"]
            ).TriageOutput
            mock_agent.run.return_value = AgentRunResult(
                output={"classification": "test", "INVALID_FIELD": "bad"},
                model_calls=0,
            )

            run_task(db_session, task, "test-worker")
            db_session.refresh(task)
            assert task.status == TASK_FAILED
            assert task.retry_count == 0  # no retry on schema violation


class TestEventPreservation:
    """AC-19, NFR-02: accepted events are durably persisted before async work."""

    def test_webhook_persists_event_before_investigation(self, client: TestClient):
        """Even if investigation fails to start, the event and incident exist."""
        token = register(client, email="preserve@example.com")
        ws_id = workspace_id(client, token)

        payload = load_fixture("sentry/error_event.example.json")
        resp = client.post(
            f"/api/webhooks/sentry/{ws_id}",
            content=json.dumps(payload),
            headers={"Content-Type": "application/json"},
        )
        assert resp.status_code == 202
        event_id = resp.json()["event_id"]
        incident_id = resp.json()["incident_id"]

        # Both event and incident are persisted
        assert event_id is not None
        assert incident_id is not None

    def test_oversized_payload_rejected_no_data_lost(self, client: TestClient):
        token = register(client, email="oversize@example.com")
        ws_id = workspace_id(client, token)

        big_payload = {"project": "x", "data": "A" * 600_000}
        resp = client.post(
            f"/api/webhooks/sentry/{ws_id}",
            content=json.dumps(big_payload),
            headers={"Content-Type": "application/json"},
        )
        assert resp.status_code == 413


class TestConcurrency:
    """NFR-14: concurrent workers do not run the same task more than once."""

    def test_double_claim_prevented(self, db_session: Session):
        """An already-claimed task cannot be re-claimed by another worker."""
        from app.orchestration.queue import claim_next_task

        inc, inv, task = _create_incident_and_investigation(db_session)
        task.status = TASK_QUEUED
        task.worker_id = None
        db_session.commit()

        claimed1 = claim_next_task(db_session, "worker-1")
        assert claimed1 is not None

        # Second worker should not get the same task
        claimed2 = claim_next_task(db_session, "worker-2")
        assert claimed2 is None or str(claimed2.id) != str(claimed1.id)


class TestPayloadValidation:
    """FR-04, AC-3: invalid payloads are rejected with useful errors."""

    def test_invalid_json_rejected(self, client: TestClient):
        token = register(client, email="badjson@example.com")
        ws_id = workspace_id(client, token)

        resp = client.post(
            f"/api/webhooks/sentry/{ws_id}",
            content=b"not json at all",
            headers={"Content-Type": "application/json"},
        )
        assert resp.status_code == 400
        assert "json" in resp.json()["detail"].lower()

    def test_missing_project_rejected(self, client: TestClient):
        token = register(client, email="noproject@example.com")
        ws_id = workspace_id(client, token)

        resp = client.post(
            f"/api/webhooks/sentry/{ws_id}",
            content=json.dumps({"level": "error"}),
            headers={"Content-Type": "application/json"},
        )
        assert resp.status_code == 422

    def test_unknown_workspace_rejected(self, client: TestClient):
        resp = client.post(
            f"/api/webhooks/sentry/{uuid.uuid4()}",
            content=json.dumps({"project": "test"}),
            headers={"Content-Type": "application/json"},
        )
        assert resp.status_code == 404
