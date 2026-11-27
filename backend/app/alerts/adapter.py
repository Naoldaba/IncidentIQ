"""Alert signal adapter — normalize, persist, associate (FR-41, AC-22).

The adapter accepts a provider-neutral ``AlertWebhookPayload``, resolves the
target service by name, persists an ``AlertSignal``, and optionally associates
it with an existing incident. Unsupported sources are marked ``unsupported``.
"""

from __future__ import annotations

import uuid
from typing import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.logging_config import get_logger
from app.models.alert_signal import (
    SIGNAL_ASSOCIATED,
    SIGNAL_NEW,
    SIGNAL_UNSUPPORTED,
    AlertSignal,
)
from app.models.service import Service
from app.schemas.alert_signal import AlertWebhookPayload

logger = get_logger("incidentiq.alerts.adapter")

SUPPORTED_SOURCES = {"webhook", "manual", "prometheus", "datadog", "pagerduty", "grafana"}


def ingest_alert(
    db: Session,
    workspace_id: uuid.UUID,
    payload: AlertWebhookPayload,
    *,
    commit: bool = True,
) -> AlertSignal:
    """Normalize and persist an alert signal (FR-41, AC-22).

    Resolves the service by name within the workspace. If the source is not in
    the supported set, the signal is persisted with status ``unsupported``.
    """
    source_lower = payload.source.strip().lower()
    is_supported = source_lower in SUPPORTED_SOURCES

    service_id: uuid.UUID | None = None
    if payload.service_name:
        svc = db.scalar(
            select(Service).where(
                Service.workspace_id == workspace_id,
                Service.name == payload.service_name,
            )
        )
        if svc:
            service_id = svc.id

    signal = AlertSignal(
        workspace_id=workspace_id,
        service_id=service_id,
        source=source_lower,
        source_id=payload.source_id,
        alert_name=payload.alert_name,
        severity=payload.severity,
        description=payload.description,
        metric_name=payload.metric_name,
        metric_value=payload.metric_value,
        threshold=payload.threshold,
        status=SIGNAL_NEW if is_supported else SIGNAL_UNSUPPORTED,
        service_name=payload.service_name,
        environment=payload.environment,
        occurred_at=payload.occurred_at,
        raw_payload=payload.raw_payload,
    )
    db.add(signal)
    if commit:
        db.commit()
        db.refresh(signal)

    if not is_supported:
        logger.warning("Unsupported alert source '%s' — signal marked unsupported.", source_lower)

    return signal


def associate_signal(
    db: Session,
    signal: AlertSignal,
    *,
    service_id: uuid.UUID | None = None,
    incident_id: uuid.UUID | None = None,
    commit: bool = True,
) -> AlertSignal:
    """Associate an alert signal with a service and/or incident (FR-41)."""
    if service_id:
        signal.service_id = service_id
    if incident_id:
        signal.incident_id = incident_id
    if signal.service_id or signal.incident_id:
        signal.status = SIGNAL_ASSOCIATED
    if commit:
        db.commit()
        db.refresh(signal)
    return signal


def dismiss_signal(
    db: Session, signal: AlertSignal, *, commit: bool = True,
) -> AlertSignal:
    """Dismiss an alert signal."""
    from app.models.alert_signal import SIGNAL_DISMISSED
    signal.status = SIGNAL_DISMISSED
    if commit:
        db.commit()
        db.refresh(signal)
    return signal


def list_signals(
    db: Session,
    workspace_id: uuid.UUID,
    *,
    service_id: uuid.UUID | None = None,
    status: str | None = None,
    source: str | None = None,
    limit: int = 50,
) -> Sequence[AlertSignal]:
    """List alert signals for a workspace, most recent first."""
    stmt = select(AlertSignal).where(AlertSignal.workspace_id == workspace_id)
    if service_id:
        stmt = stmt.where(AlertSignal.service_id == service_id)
    if status:
        stmt = stmt.where(AlertSignal.status == status)
    if source:
        stmt = stmt.where(AlertSignal.source == source)
    stmt = stmt.order_by(AlertSignal.created_at.desc()).limit(limit)
    return db.scalars(stmt).all()
