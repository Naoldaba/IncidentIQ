"""Payload normalization unit tests (FR-04, FR-05)."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.intake.normalize import (
    PayloadValidationError,
    normalize_manual,
    normalize_sentry,
    severity_for_level,
)
from app.models.event import EVENT_TYPE_ERROR, EVENT_TYPE_ISSUE_ALERT, SOURCE_SENTRY
from tests.conftest import load_fixture


def test_normalize_sentry_issue_alert_wrapper():
    payload = load_fixture("sentry/issue_alert.example.json")
    n = normalize_sentry(payload)
    assert n.source == SOURCE_SENTRY
    assert n.event_type == EVENT_TYPE_ISSUE_ALERT
    assert n.service_name == "checkout-api"
    assert n.environment == "production"
    assert n.error_type == "OperationalError"
    assert n.trace_id == "9f8e7d6c5b4a39281706f5e4d3c2b1a0"
    assert n.fingerprint == "db-pool-exhausted"
    assert n.external_id == "a1b2c3d4e5f60718293a4b5c6d7e8f90"
    assert n.dedup_key == "sentry:a1b2c3d4e5f60718293a4b5c6d7e8f90"
    assert n.severity == "high"  # level "error"
    assert n.stack_trace and "acquire" in n.stack_trace


def test_normalize_sentry_direct_error_event():
    payload = load_fixture("sentry/error_event.example.json")
    n = normalize_sentry(payload)
    assert n.event_type == EVENT_TYPE_ERROR
    assert n.service_name == "payments-worker"
    assert n.fingerprint == "stripe-timeout"
    assert n.occurred_at.tzinfo is not None


def test_normalize_sentry_missing_project_rejected():
    with pytest.raises(PayloadValidationError):
        normalize_sentry({"event_id": "x", "level": "error"})


def test_severity_mapping():
    assert severity_for_level("fatal") == "critical"
    assert severity_for_level("error") == "high"
    assert severity_for_level("warning") == "medium"
    assert severity_for_level("info") == "low"
    assert severity_for_level(None) == "medium"
    assert severity_for_level("weird") == "medium"


def test_normalize_manual_requires_title_and_service():
    with pytest.raises(PayloadValidationError):
        normalize_manual(
            title="  ",
            service="checkout",
            environment=None,
            level=None,
            description=None,
            error_type=None,
            error_message=None,
            fingerprint=None,
            trace_id=None,
            occurred_at=None,
            dedup_key=None,
        )


def test_normalize_manual_fingerprint_fallback_and_redaction():
    n = normalize_manual(
        title="Checkout 500s",
        service="checkout-api",
        environment="production",
        level="error",
        description="token=ghp_0123456789abcdefghijABCDEFGHIJ0123",
        error_type="OperationalError",
        error_message="password=hunter2 in connection string",
        fingerprint=None,
        trace_id="abc",
        occurred_at=datetime(2026, 11, 26, tzinfo=timezone.utc),
        dedup_key=None,
    )
    assert n.fingerprint == "OperationalError"  # falls back to error_type
    assert "hunter2" not in (n.error_message or "")
    assert "ghp_" not in (n.stack_trace or "")
    assert n.dedup_key.startswith("manual:")


def test_normalize_manual_explicit_dedup_key_is_stable():
    kwargs = dict(
        title="t",
        service="s",
        environment=None,
        level=None,
        description=None,
        error_type=None,
        error_message=None,
        fingerprint="fp",
        trace_id=None,
        occurred_at=None,
        dedup_key="my-key",
    )
    a = normalize_manual(**kwargs)
    b = normalize_manual(**kwargs)
    assert a.dedup_key == b.dedup_key == "manual:my-key"
