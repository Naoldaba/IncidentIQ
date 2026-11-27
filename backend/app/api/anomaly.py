"""Anomaly detection API (FR-30, §4.5, §10, AC-18).

Anomaly alerts are pending triage — not automatically incidents (§4.5). Users
can list, dismiss, acknowledge, or promote anomalies. A manual detection
trigger endpoint is provided for the prototype (§8.1).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentUser, DbSession
from app.config import get_settings
from app.anomaly.service import (
    acknowledge_anomaly,
    dismiss_anomaly,
    get_anomaly,
    list_anomalies,
    promote_anomaly,
    trigger_detection,
)
from app.schemas.anomaly import AnomalyPromoteRequest, AnomalyResponse

router = APIRouter(prefix="/api/anomalies", tags=["anomalies"])


@router.get("", response_model=list[AnomalyResponse])
def list_anomalies_endpoint(
    current_user: CurrentUser,
    db: DbSession,
    anomaly_status: str | None = Query(default=None, alias="status"),
    service_name: str | None = Query(default=None),
) -> list:
    return list_anomalies(
        db,
        current_user.workspace_id,
        status=anomaly_status,
        service_name=service_name,
    )


@router.get("/{anomaly_id}", response_model=AnomalyResponse)
def get_anomaly_endpoint(
    anomaly_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
) -> AnomalyResponse:
    anomaly = get_anomaly(db, current_user.workspace_id, anomaly_id)
    if anomaly is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Anomaly not found.")
    return anomaly  # type: ignore[return-value]


@router.post("/{anomaly_id}/dismiss", response_model=AnomalyResponse)
def dismiss_anomaly_endpoint(
    anomaly_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
) -> AnomalyResponse:
    anomaly = get_anomaly(db, current_user.workspace_id, anomaly_id)
    if anomaly is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Anomaly not found.")
    return dismiss_anomaly(db, anomaly)  # type: ignore[return-value]


@router.post("/{anomaly_id}/acknowledge", response_model=AnomalyResponse)
def acknowledge_anomaly_endpoint(
    anomaly_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
) -> AnomalyResponse:
    anomaly = get_anomaly(db, current_user.workspace_id, anomaly_id)
    if anomaly is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Anomaly not found.")
    return acknowledge_anomaly(db, anomaly)  # type: ignore[return-value]


@router.post("/{anomaly_id}/promote", response_model=AnomalyResponse)
def promote_anomaly_endpoint(
    anomaly_id: uuid.UUID,
    payload: AnomalyPromoteRequest,
    current_user: CurrentUser,
    db: DbSession,
) -> AnomalyResponse:
    anomaly = get_anomaly(db, current_user.workspace_id, anomaly_id)
    if anomaly is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Anomaly not found.")
    return promote_anomaly(db, anomaly, payload.incident_id)  # type: ignore[return-value]


@router.post("/detect", response_model=list[AnomalyResponse])
def run_detection_endpoint(
    current_user: CurrentUser,
    db: DbSession,
    threshold: float | None = Query(default=None, ge=0.5, le=10.0),
    window_hours: int | None = Query(default=None, ge=24, le=720),
) -> list:
    """Trigger anomaly detection for the workspace (prototype, §8.1)."""
    settings = get_settings()
    return trigger_detection(
        db, current_user.workspace_id,
        threshold=threshold if threshold is not None else settings.anomaly_threshold,
        window_hours=window_hours if window_hours is not None else settings.anomaly_baseline_window_hours,
    )
