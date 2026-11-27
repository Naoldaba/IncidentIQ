"""Alert signal API endpoints (FR-41, §10, §12).

Provider-neutral alert/metric intake and management. All list/detail endpoints
are authenticated and workspace-scoped. The webhook endpoint validates payloads
but uses a simpler auth model (workspace token or API key) for external
monitoring providers.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentUser, DbSession
from app.alerts.adapter import (
    associate_signal,
    dismiss_signal,
    ingest_alert,
    list_signals,
)
from app.models.alert_signal import AlertSignal
from app.schemas.alert_signal import (
    AlertAssociateRequest,
    AlertSignalResponse,
    AlertWebhookPayload,
)

router = APIRouter(prefix="/api/alerts", tags=["alerts"])


@router.get("", response_model=list[AlertSignalResponse])
def list_alerts(
    current_user: CurrentUser,
    db: DbSession,
    service_id: uuid.UUID | None = Query(default=None),
    alert_status: str | None = Query(default=None, alias="status"),
    source: str | None = Query(default=None),
    limit: int = Query(default=50, le=200),
) -> list[AlertSignal]:
    """List alert signals for the workspace (FR-41, §10)."""
    return list(
        list_signals(
            db,
            current_user.workspace_id,
            service_id=service_id,
            status=alert_status,
            source=source,
            limit=limit,
        )
    )


@router.post("/ingest", response_model=AlertSignalResponse, status_code=status.HTTP_201_CREATED)
def ingest_alert_signal(
    payload: AlertWebhookPayload,
    current_user: CurrentUser,
    db: DbSession,
) -> AlertSignal:
    """Ingest a normalized alert signal (FR-41, AC-22).

    Normalizes the payload, resolves the service, and persists the signal.
    Unsupported sources are marked as such but still stored.
    """
    return ingest_alert(db, current_user.workspace_id, payload)


@router.get("/{signal_id}", response_model=AlertSignalResponse)
def get_alert(
    signal_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
) -> AlertSignal:
    signal = db.get(AlertSignal, signal_id)
    if signal is None or signal.workspace_id != current_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Alert signal not found.",
        )
    return signal


@router.post("/{signal_id}/associate", response_model=AlertSignalResponse)
def associate_alert(
    signal_id: uuid.UUID,
    payload: AlertAssociateRequest,
    current_user: CurrentUser,
    db: DbSession,
) -> AlertSignal:
    """Associate an alert signal with a service or incident (FR-41)."""
    signal = db.get(AlertSignal, signal_id)
    if signal is None or signal.workspace_id != current_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Alert signal not found.",
        )
    return associate_signal(
        db, signal,
        service_id=payload.service_id,
        incident_id=payload.incident_id,
    )


@router.post("/{signal_id}/dismiss", response_model=AlertSignalResponse)
def dismiss_alert(
    signal_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
) -> AlertSignal:
    """Dismiss an alert signal."""
    signal = db.get(AlertSignal, signal_id)
    if signal is None or signal.workspace_id != current_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Alert signal not found.",
        )
    return dismiss_signal(db, signal)
