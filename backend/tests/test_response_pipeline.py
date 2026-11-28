"""Integration tests for the response pipeline (Phase 10, SRS §14.1 task 4).

Tests GitHub retrieval/issue creation, the approval flow, the action executor,
and the reporting agent output. Uses mocked HTTP to avoid real GitHub calls.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy.orm import Session

from app.models.incident import Incident
from app.models.response import (
    ACTION_GITHUB_ISSUE,
    ActionLog,
    DECISION_APPROVED,
    DECISION_PENDING,
    DECISION_REJECTED,
    EXEC_FAILED,
    EXEC_PENDING,
    EXEC_SUCCESS,
)
from app.models.workspace import User, Workspace
from app.response.approvals import (
    ApprovalError,
    approve_action,
    propose_action,
    reject_action,
)
from app.response.executor import execute_action


def _setup_workspace(db: Session):
    """Create a workspace + user for approval tests."""
    ws = Workspace(name="Test Workspace")
    db.add(ws)
    db.flush()

    from app.security.passwords import hash_password

    user = User(
        workspace_id=ws.id,
        email="approver@example.com",
        hashed_password=hash_password("test1234!"),
        name="Test Approver",
        role="owner",
    )
    db.add(user)
    db.flush()

    inc = Incident(
        workspace_id=ws.id,
        title="Response pipeline test",
        service_name="test-svc",
        severity="high",
        status="investigating",
        environment="production",
        grouping_key="test-svc:production:resp-pipeline-fp",
        fingerprint="resp-pipeline-fp",
        event_count=1,
        first_seen_at=datetime.now(timezone.utc),
        last_seen_at=datetime.now(timezone.utc),
    )
    db.add(inc)
    db.flush()
    return ws, user, inc


class TestApprovalWorkflow:
    """FR-27, §12: approval-controlled actions require human approval."""

    def test_propose_creates_pending_action(self, db_session: Session):
        ws, user, inc = _setup_workspace(db_session)
        action = propose_action(
            db_session,
            workspace_id=ws.id,
            incident_id=inc.id,
            investigation_id=None,
            action_type=ACTION_GITHUB_ISSUE,
            action_details={"repo_full_name": "owner/repo", "title": "Test"},
        )
        db_session.commit()
        assert action.decision == DECISION_PENDING
        assert action.execution_outcome == EXEC_PENDING

    def test_approve_changes_decision(self, db_session: Session):
        ws, user, inc = _setup_workspace(db_session)
        action = propose_action(
            db_session,
            workspace_id=ws.id,
            incident_id=inc.id,
            investigation_id=None,
            action_type=ACTION_GITHUB_ISSUE,
            action_details={"repo_full_name": "owner/repo", "title": "Test"},
        )
        db_session.commit()

        approve_action(db_session, action.id, user, rationale="Looks good")
        db_session.commit()
        db_session.refresh(action)
        assert action.decision == DECISION_APPROVED
        assert action.decided_by_user_id == user.id

    def test_reject_prevents_execution(self, db_session: Session):
        ws, user, inc = _setup_workspace(db_session)
        action = propose_action(
            db_session,
            workspace_id=ws.id,
            incident_id=inc.id,
            investigation_id=None,
            action_type=ACTION_GITHUB_ISSUE,
            action_details={"repo_full_name": "owner/repo", "title": "Test"},
        )
        db_session.commit()

        reject_action(db_session, action.id, user, rationale="Not needed")
        db_session.commit()
        db_session.refresh(action)
        assert action.decision == DECISION_REJECTED

        with pytest.raises(ApprovalError, match="not been approved"):
            execute_action(db_session, action)

    def test_cannot_approve_twice(self, db_session: Session):
        ws, user, inc = _setup_workspace(db_session)
        action = propose_action(
            db_session,
            workspace_id=ws.id,
            incident_id=inc.id,
            investigation_id=None,
            action_type=ACTION_GITHUB_ISSUE,
            action_details={"repo_full_name": "owner/repo", "title": "Test"},
        )
        db_session.commit()

        approve_action(db_session, action.id, user)
        db_session.commit()

        with pytest.raises(ApprovalError, match="already"):
            approve_action(db_session, action.id, user)

    def test_cross_workspace_access_denied(self, db_session: Session):
        ws1, user1, inc1 = _setup_workspace(db_session)
        ws2 = Workspace(name="Other Workspace")
        db_session.add(ws2)
        db_session.flush()

        from app.security.passwords import hash_password

        other_user = User(
            workspace_id=ws2.id,
            email="other@example.com",
            hashed_password=hash_password("test1234!"),
            name="Other User",
            role="owner",
        )
        db_session.add(other_user)
        db_session.flush()

        action = propose_action(
            db_session,
            workspace_id=ws1.id,
            incident_id=inc1.id,
            investigation_id=None,
            action_type=ACTION_GITHUB_ISSUE,
            action_details={"title": "Test"},
        )
        db_session.commit()

        with pytest.raises(ApprovalError, match="not found"):
            approve_action(db_session, action.id, other_user)

    def test_unknown_action_type_rejected(self, db_session: Session):
        ws, user, inc = _setup_workspace(db_session)
        with pytest.raises(ApprovalError, match="Unknown"):
            propose_action(
                db_session,
                workspace_id=ws.id,
                incident_id=inc.id,
                investigation_id=None,
                action_type="deploy_to_production",
                action_details={},
            )


class TestGitHubIssueCreation:
    """FR-28: GitHub issue creation through the executor."""

    @patch("app.response.github_issues.httpx.Client")
    @patch("app.response.github_issues.resolve_github_token")
    def test_successful_issue_creation(self, mock_resolve, mock_client_cls, db_session: Session):
        ws, user, inc = _setup_workspace(db_session)
        mock_resolve.return_value = "ghp_test_token"

        mock_resp = MagicMock()
        mock_resp.status_code = 201
        mock_resp.json.return_value = {
            "number": 42,
            "html_url": "https://github.com/owner/repo/issues/42",
        }
        mock_client = MagicMock()
        mock_client.__enter__ = MagicMock(return_value=mock_client)
        mock_client.__exit__ = MagicMock(return_value=False)
        mock_client.post.return_value = mock_resp
        mock_client_cls.return_value = mock_client

        action = propose_action(
            db_session,
            workspace_id=ws.id,
            incident_id=inc.id,
            investigation_id=None,
            action_type=ACTION_GITHUB_ISSUE,
            action_details={
                "repo_full_name": "owner/repo",
                "title": "Test issue",
                "body": "Test body",
            },
        )
        db_session.commit()
        approve_action(db_session, action.id, user)
        db_session.commit()

        result = execute_action(db_session, action)
        db_session.commit()
        db_session.refresh(result)
        assert result.execution_outcome == EXEC_SUCCESS
        assert result.external_reference is not None

    @patch("app.response.github_issues.httpx.Client")
    @patch("app.response.github_issues.resolve_github_token")
    def test_github_api_failure_records_error(self, mock_resolve, mock_client_cls, db_session: Session):
        ws, user, inc = _setup_workspace(db_session)
        mock_resolve.return_value = "ghp_test_token"

        mock_resp = MagicMock()
        mock_resp.status_code = 403
        mock_resp.text = "API rate limit exceeded"
        mock_client = MagicMock()
        mock_client.__enter__ = MagicMock(return_value=mock_client)
        mock_client.__exit__ = MagicMock(return_value=False)
        mock_client.post.return_value = mock_resp
        mock_client_cls.return_value = mock_client

        action = propose_action(
            db_session,
            workspace_id=ws.id,
            incident_id=inc.id,
            investigation_id=None,
            action_type=ACTION_GITHUB_ISSUE,
            action_details={
                "repo_full_name": "owner/repo",
                "title": "Test issue",
                "body": "Test body",
            },
        )
        db_session.commit()
        approve_action(db_session, action.id, user)
        db_session.commit()

        result = execute_action(db_session, action)
        db_session.commit()
        db_session.refresh(result)
        assert result.execution_outcome == EXEC_FAILED
        assert result.execution_error is not None

    def test_no_repo_records_error(self, db_session: Session):
        ws, user, inc = _setup_workspace(db_session)
        action = propose_action(
            db_session,
            workspace_id=ws.id,
            incident_id=inc.id,
            investigation_id=None,
            action_type=ACTION_GITHUB_ISSUE,
            action_details={"title": "Test issue", "body": "No repo"},
        )
        db_session.commit()
        approve_action(db_session, action.id, user)
        db_session.commit()

        result = execute_action(db_session, action)
        db_session.commit()
        db_session.refresh(result)
        assert result.execution_outcome == EXEC_FAILED

    def test_unapproved_action_cannot_execute(self, db_session: Session):
        ws, user, inc = _setup_workspace(db_session)
        action = propose_action(
            db_session,
            workspace_id=ws.id,
            incident_id=inc.id,
            investigation_id=None,
            action_type=ACTION_GITHUB_ISSUE,
            action_details={"title": "Test"},
        )
        db_session.commit()

        with pytest.raises(ApprovalError, match="not been approved"):
            execute_action(db_session, action)


class TestAuditTrail:
    """FR-34, NFR-17: approval records include full context."""

    def test_approval_creates_audit_events(self, db_session: Session):
        from app.models.audit import AuditEvent

        ws, user, inc = _setup_workspace(db_session)
        action = propose_action(
            db_session,
            workspace_id=ws.id,
            incident_id=inc.id,
            investigation_id=None,
            action_type=ACTION_GITHUB_ISSUE,
            action_details={"title": "Audit test"},
        )
        db_session.commit()

        approve_action(db_session, action.id, user, rationale="Test approval")
        db_session.commit()

        from sqlalchemy import select

        audits = db_session.scalars(
            select(AuditEvent).where(AuditEvent.workspace_id == ws.id)
        ).all()
        operations = [a.operation for a in audits]
        assert "action.proposed" in operations
        assert "action.approved" in operations
