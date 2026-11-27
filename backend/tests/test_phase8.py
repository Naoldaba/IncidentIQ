"""Phase 8 — Notifications, metrics/alert intake & feedback tests.

Tests cover:
  - Notification CRUD and delivery tracking (FR-33, FR-42, FR-43, NFR-16)
  - Bounded retries that don't block intake
  - Slack signature validation (§8.2)
  - Alert signal ingestion and normalization (FR-41, AC-22)
  - Unsupported source rejection (AC-22)
  - Alert association with services/incidents
  - Feedback record CRUD (FR-44)
  - Approval gating — unapproved records not indexed (AC-21)
  - Feedback retirement
  - API endpoints for all three subsystems
"""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.alert_signal import (
    SIGNAL_ASSOCIATED,
    SIGNAL_DISMISSED,
    SIGNAL_NEW,
    SIGNAL_UNSUPPORTED,
    AlertSignal,
)
from app.models.feedback import (
    FB_APPROVED,
    FB_DRAFT,
    FB_RETIRED,
    FeedbackRecord,
)
from app.models.incident import Incident, STATUS_NEW, STATUS_RESOLVED
from app.models.knowledge import KR_APPROVED, KR_DRAFT, KnowledgeRecord
from app.models.notification import (
    CHANNEL_EMAIL,
    CHANNEL_IN_APP,
    CHANNEL_SLACK,
    DELIVERY_DELIVERED,
    DELIVERY_FAILED,
    DELIVERY_PENDING,
    Notification,
)
from app.models.service import Service
from app.models.workspace import User, Workspace
from app.notifications.slack import verify_slack_signature

from tests.conftest import auth_header, register


# --- Helpers ------------------------------------------------------------------

def _create_workspace_and_user(db: Session) -> tuple[Workspace, User]:
    ws = Workspace(name="Test SRE")
    db.add(ws)
    db.flush()
    user = User(
        workspace_id=ws.id,
        email="tester@example.com",
        name="Tester",
        role="admin",
        hashed_password="fake",
    )
    db.add(user)
    db.flush()
    return ws, user


def _create_service(db: Session, ws: Workspace) -> Service:
    svc = Service(
        workspace_id=ws.id,
        name="api-gateway",
        environment="production",
    )
    db.add(svc)
    db.flush()
    return svc


def _create_incident(db: Session, ws: Workspace, svc: Service, **kw) -> Incident:
    now = datetime.now(timezone.utc)
    return _add(db, Incident(
        workspace_id=ws.id,
        service_id=svc.id,
        title="Test Incident",
        severity="high",
        status=kw.get("status", STATUS_NEW),
        service_name=svc.name,
        environment=svc.environment,
        grouping_key=f"test:{svc.name}:{uuid.uuid4().hex[:8]}",
        first_seen_at=now,
        last_seen_at=now,
        event_count=1,
        origin="manual",
    ))


def _add(db: Session, obj):
    db.add(obj)
    db.flush()
    db.refresh(obj)
    return obj


# ==============================================================================
# SLACK SIGNATURE VALIDATION (§8.2)
# ==============================================================================

class TestSlackSignature:
    def test_valid_signature(self):
        import hashlib, hmac
        secret = "test_signing_secret"
        ts = str(int(time.time()))
        body = b'{"type":"url_verification","challenge":"abc"}'
        sig_base = f"v0:{ts}:{body.decode()}"
        expected = "v0=" + hmac.new(
            secret.encode(), sig_base.encode(), hashlib.sha256,
        ).hexdigest()

        assert verify_slack_signature(
            signing_secret=secret,
            timestamp=ts,
            body=body,
            signature=expected,
        )

    def test_invalid_signature(self):
        assert not verify_slack_signature(
            signing_secret="secret",
            timestamp=str(int(time.time())),
            body=b"body",
            signature="v0=invalid",
        )

    def test_stale_timestamp(self):
        assert not verify_slack_signature(
            signing_secret="secret",
            timestamp=str(int(time.time()) - 600),
            body=b"body",
            signature="v0=anything",
        )

    def test_missing_fields(self):
        assert not verify_slack_signature(
            signing_secret="secret",
            timestamp="",
            body=b"body",
            signature="v0=anything",
        )


# ==============================================================================
# NOTIFICATION SERVICE (FR-33, FR-42, FR-43, NFR-16)
# ==============================================================================

class TestNotificationService:
    def test_create_in_app_notification(self, db_session: Session):
        ws, user = _create_workspace_and_user(db_session)
        from app.notifications.service import create_notification, deliver_notification

        notif = create_notification(
            db_session,
            workspace_id=ws.id,
            channel=CHANNEL_IN_APP,
            kind="incident_new",
            recipient="dashboard",
            body="New incident detected",
        )
        assert notif.delivery_status == DELIVERY_PENDING
        assert notif.channel == CHANNEL_IN_APP

        notif = deliver_notification(db_session, notif)
        assert notif.delivery_status == DELIVERY_DELIVERED

    def test_failed_delivery_increments_retry(self, db_session: Session):
        ws, user = _create_workspace_and_user(db_session)
        from app.notifications.service import create_notification, deliver_notification

        notif = create_notification(
            db_session,
            workspace_id=ws.id,
            channel=CHANNEL_SLACK,
            kind="incident_new",
            recipient="#alerts",
            body="Test",
            max_retries=2,
        )
        # Slack is not configured, so delivery should fail
        notif = deliver_notification(db_session, notif)
        assert notif.retry_count == 1
        assert notif.delivery_error is not None

        # Second attempt
        notif = deliver_notification(db_session, notif)
        assert notif.retry_count == 2
        assert notif.delivery_status == DELIVERY_FAILED

    def test_list_notifications(self, db_session: Session):
        ws, user = _create_workspace_and_user(db_session)
        from app.notifications.service import create_notification, list_notifications

        for i in range(3):
            create_notification(
                db_session,
                workspace_id=ws.id,
                channel=CHANNEL_IN_APP,
                kind="incident_status",
                recipient="dashboard",
                body=f"Update {i}",
            )

        results = list_notifications(db_session, ws.id)
        assert len(results) == 3


# ==============================================================================
# ALERT SIGNAL ADAPTER (FR-41, AC-22)
# ==============================================================================

class TestAlertAdapter:
    def test_ingest_supported_source(self, db_session: Session):
        ws, user = _create_workspace_and_user(db_session)
        svc = _create_service(db_session, ws)
        from app.alerts.adapter import ingest_alert
        from app.schemas.alert_signal import AlertWebhookPayload

        payload = AlertWebhookPayload(
            source="webhook",
            alert_name="High CPU Usage",
            severity="warning",
            service_name="api-gateway",
            metric_name="cpu_usage",
            metric_value=92.5,
            threshold=80.0,
        )
        signal = ingest_alert(db_session, ws.id, payload)
        assert signal.status == SIGNAL_NEW
        assert signal.service_id == svc.id
        assert signal.metric_value == 92.5

    def test_ingest_unsupported_source(self, db_session: Session):
        ws, user = _create_workspace_and_user(db_session)
        from app.alerts.adapter import ingest_alert
        from app.schemas.alert_signal import AlertWebhookPayload

        payload = AlertWebhookPayload(
            source="unknown_provider",
            alert_name="Some Alert",
            severity="info",
        )
        signal = ingest_alert(db_session, ws.id, payload)
        assert signal.status == SIGNAL_UNSUPPORTED

    def test_associate_signal(self, db_session: Session):
        ws, user = _create_workspace_and_user(db_session)
        svc = _create_service(db_session, ws)
        incident = _create_incident(db_session, ws, svc)
        from app.alerts.adapter import associate_signal, ingest_alert
        from app.schemas.alert_signal import AlertWebhookPayload

        payload = AlertWebhookPayload(
            source="webhook",
            alert_name="Memory Alert",
            severity="critical",
        )
        signal = ingest_alert(db_session, ws.id, payload)
        signal = associate_signal(
            db_session, signal,
            service_id=svc.id,
            incident_id=incident.id,
        )
        assert signal.status == SIGNAL_ASSOCIATED
        assert signal.incident_id == incident.id

    def test_dismiss_signal(self, db_session: Session):
        ws, user = _create_workspace_and_user(db_session)
        from app.alerts.adapter import dismiss_signal, ingest_alert
        from app.schemas.alert_signal import AlertWebhookPayload

        payload = AlertWebhookPayload(
            source="manual",
            alert_name="Test",
            severity="info",
        )
        signal = ingest_alert(db_session, ws.id, payload)
        signal = dismiss_signal(db_session, signal)
        assert signal.status == SIGNAL_DISMISSED


# ==============================================================================
# FEEDBACK LOOP (FR-44, §9.2, AC-21)
# ==============================================================================

class TestFeedbackService:
    def test_create_draft_feedback(self, db_session: Session):
        ws, user = _create_workspace_and_user(db_session)
        svc = _create_service(db_session, ws)
        incident = _create_incident(db_session, ws, svc)
        from app.feedback.service import create_feedback

        record = create_feedback(
            db_session,
            workspace_id=ws.id,
            incident_id=incident.id,
            author_id=user.id,
            feedback_type="confirmed_root_cause",
            content="Database connection pool exhausted due to leaked connections.",
        )
        assert record.status == FB_DRAFT
        assert record.is_indexed is False

    def test_approve_indexes_into_knowledge(self, db_session: Session):
        """AC-21: approved feedback is indexed; unapproved is not."""
        ws, user = _create_workspace_and_user(db_session)
        svc = _create_service(db_session, ws)
        incident = _create_incident(db_session, ws, svc, status=STATUS_RESOLVED)

        # Create an approved knowledge record for the incident
        kr = _add(db_session, KnowledgeRecord(
            workspace_id=ws.id,
            source_incident_id=incident.id,
            status=KR_APPROVED,
            title="Test Incident",
            summary="Test summary",
            service_name=svc.name,
            severity="high",
        ))

        from app.feedback.service import create_feedback, approve_feedback

        record = create_feedback(
            db_session,
            workspace_id=ws.id,
            incident_id=incident.id,
            author_id=user.id,
            feedback_type="confirmed_root_cause",
            content="Connection pool leak confirmed.",
        )
        assert record.is_indexed is False

        record = approve_feedback(db_session, record, user_id=user.id)
        assert record.status == FB_APPROVED
        assert record.is_indexed is True

        # Verify the knowledge record was enriched
        db_session.refresh(kr)
        assert kr.root_cause == "Connection pool leak confirmed."

    def test_unapproved_not_indexed(self, db_session: Session):
        """AC-21: unapproved corrections are not added to retrieval."""
        ws, user = _create_workspace_and_user(db_session)
        svc = _create_service(db_session, ws)
        incident = _create_incident(db_session, ws, svc)
        from app.feedback.service import create_feedback

        record = create_feedback(
            db_session,
            workspace_id=ws.id,
            incident_id=incident.id,
            author_id=user.id,
            feedback_type="correction",
            content="Some correction.",
        )
        assert record.is_indexed is False
        assert record.status == FB_DRAFT

    def test_retire_feedback(self, db_session: Session):
        ws, user = _create_workspace_and_user(db_session)
        svc = _create_service(db_session, ws)
        incident = _create_incident(db_session, ws, svc)
        from app.feedback.service import create_feedback, approve_feedback, retire_feedback

        record = create_feedback(
            db_session,
            workspace_id=ws.id,
            incident_id=incident.id,
            author_id=user.id,
            feedback_type="general",
            content="Some feedback.",
        )
        record = approve_feedback(db_session, record, user_id=user.id)
        record = retire_feedback(db_session, record)
        assert record.status == FB_RETIRED
        assert record.is_indexed is False

    def test_cannot_approve_non_draft(self, db_session: Session):
        ws, user = _create_workspace_and_user(db_session)
        svc = _create_service(db_session, ws)
        incident = _create_incident(db_session, ws, svc)
        from app.feedback.service import (
            FeedbackError,
            approve_feedback,
            create_feedback,
            retire_feedback,
        )

        record = create_feedback(
            db_session,
            workspace_id=ws.id,
            incident_id=incident.id,
            author_id=user.id,
            feedback_type="general",
            content="Test.",
        )
        record = approve_feedback(db_session, record, user_id=user.id)
        with pytest.raises(FeedbackError):
            approve_feedback(db_session, record, user_id=user.id)

    def test_update_draft_only(self, db_session: Session):
        ws, user = _create_workspace_and_user(db_session)
        svc = _create_service(db_session, ws)
        incident = _create_incident(db_session, ws, svc)
        from app.feedback.service import (
            FeedbackError,
            approve_feedback,
            create_feedback,
            update_feedback,
        )

        record = create_feedback(
            db_session,
            workspace_id=ws.id,
            incident_id=incident.id,
            author_id=user.id,
            feedback_type="general",
            content="Original.",
        )
        record = update_feedback(db_session, record, content="Updated.")
        assert record.content == "Updated."

        record = approve_feedback(db_session, record, user_id=user.id)
        with pytest.raises(FeedbackError):
            update_feedback(db_session, record, content="Cannot update.")


# ==============================================================================
# API ENDPOINT TESTS
# ==============================================================================

class TestNotificationAPI:
    def test_list_notifications_empty(self, client: TestClient):
        token = register(client, email="n1@example.com")
        resp = client.get("/api/notifications", headers=auth_header(token))
        assert resp.status_code == 200
        assert resp.json() == []

    def test_send_in_app_notification(self, client: TestClient):
        token = register(client, email="n2@example.com")
        resp = client.post(
            "/api/notifications",
            headers=auth_header(token),
            json={
                "channel": "in_app",
                "kind": "incident_new",
                "recipient": "dashboard",
                "body": "New incident detected",
            },
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["channel"] == "in_app"
        assert data["delivery_status"] == "delivered"


class TestAlertAPI:
    def test_list_alerts_empty(self, client: TestClient):
        token = register(client, email="a1@example.com")
        resp = client.get("/api/alerts", headers=auth_header(token))
        assert resp.status_code == 200
        assert resp.json() == []

    def test_ingest_alert(self, client: TestClient):
        token = register(client, email="a2@example.com")
        resp = client.post(
            "/api/alerts/ingest",
            headers=auth_header(token),
            json={
                "source": "webhook",
                "alert_name": "High Error Rate",
                "severity": "critical",
                "metric_name": "error_rate",
                "metric_value": 15.5,
                "threshold": 5.0,
            },
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["alert_name"] == "High Error Rate"
        assert data["status"] == "new"

    def test_ingest_unsupported_source(self, client: TestClient):
        token = register(client, email="a3@example.com")
        resp = client.post(
            "/api/alerts/ingest",
            headers=auth_header(token),
            json={
                "source": "unknown_vendor",
                "alert_name": "Some Alert",
                "severity": "info",
            },
        )
        assert resp.status_code == 201
        assert resp.json()["status"] == "unsupported"

    def test_dismiss_alert(self, client: TestClient):
        token = register(client, email="a4@example.com")
        resp = client.post(
            "/api/alerts/ingest",
            headers=auth_header(token),
            json={
                "source": "manual",
                "alert_name": "Test",
                "severity": "info",
            },
        )
        signal_id = resp.json()["id"]
        resp = client.post(
            f"/api/alerts/{signal_id}/dismiss",
            headers=auth_header(token),
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "dismissed"

    def test_invalid_severity_rejected(self, client: TestClient):
        token = register(client, email="a5@example.com")
        resp = client.post(
            "/api/alerts/ingest",
            headers=auth_header(token),
            json={
                "source": "webhook",
                "alert_name": "Bad",
                "severity": "mega-critical",
            },
        )
        assert resp.status_code == 422


class TestFeedbackAPI:
    def test_list_feedback_empty(self, client: TestClient):
        token = register(client, email="f1@example.com")
        resp = client.get("/api/feedback", headers=auth_header(token))
        assert resp.status_code == 200
        assert resp.json() == []

    def test_create_and_approve_feedback(self, client: TestClient, db_session: Session):
        token = register(client, email="f2@example.com")
        # Create a service and incident first
        svc_resp = client.post(
            "/api/services",
            headers=auth_header(token),
            json={"name": "test-svc", "environment": "production"},
        )
        svc_id = svc_resp.json()["id"]
        # Create a manual incident via the event intake endpoint
        inc_resp = client.post(
            "/api/events",
            headers=auth_header(token),
            json={
                "title": "Test Incident",
                "service": "test-svc",
                "environment": "production",
                "level": "error",
            },
        )
        assert inc_resp.status_code == 201, inc_resp.text
        incident_id = inc_resp.json()["incident_id"]

        # Create feedback
        resp = client.post(
            "/api/feedback",
            headers=auth_header(token),
            json={
                "incident_id": incident_id,
                "feedback_type": "confirmed_root_cause",
                "content": "DB connection leak confirmed.",
            },
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["status"] == "draft"
        assert data["is_indexed"] is False
        fb_id = data["id"]

        # Approve
        resp = client.post(
            f"/api/feedback/{fb_id}/approve",
            headers=auth_header(token),
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "approved"

    def test_invalid_feedback_type_rejected(self, client: TestClient):
        token = register(client, email="f3@example.com")
        resp = client.post(
            "/api/feedback",
            headers=auth_header(token),
            json={
                "incident_id": str(uuid.uuid4()),
                "feedback_type": "invalid_type",
                "content": "Test.",
            },
        )
        assert resp.status_code == 422
