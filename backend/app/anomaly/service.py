"""Anomaly detection service layer (FR-30, §4.5).

Wraps the detector engine with persistence and status-management operations.
An anomaly alert is **not automatically an incident** — user/triage review
decides whether to promote it (§4.5).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.anomaly import (
    ANOMALY_ACKNOWLEDGED,
    ANOMALY_DETECTED,
    ANOMALY_DISMISSED,
    ANOMALY_PROMOTED,
    VALID_ANOMALY_STATUSES,
    Anomaly,
)
from app.anomaly.detector import run_detection


def list_anomalies(
    db: Session,
    workspace_id: uuid.UUID,
    *,
    status: str | None = None,
    service_name: str | None = None,
    limit: int = 100,
) -> list[Anomaly]:
    stmt = (
        select(Anomaly)
        .where(Anomaly.workspace_id == workspace_id)
        .order_by(Anomaly.created_at.desc())
        .limit(limit)
    )
    if status:
        stmt = stmt.where(Anomaly.status == status)
    if service_name:
        stmt = stmt.where(Anomaly.service_name == service_name)
    return list(db.scalars(stmt))


def get_anomaly(
    db: Session, workspace_id: uuid.UUID, anomaly_id: uuid.UUID,
) -> Anomaly | None:
    anomaly = db.get(Anomaly, anomaly_id)
    if anomaly is None or anomaly.workspace_id != workspace_id:
        return None
    return anomaly


def dismiss_anomaly(db: Session, anomaly: Anomaly) -> Anomaly:
    anomaly.status = ANOMALY_DISMISSED
    db.commit()
    db.refresh(anomaly)
    return anomaly


def acknowledge_anomaly(db: Session, anomaly: Anomaly) -> Anomaly:
    anomaly.status = ANOMALY_ACKNOWLEDGED
    db.commit()
    db.refresh(anomaly)
    return anomaly


def promote_anomaly(
    db: Session, anomaly: Anomaly, incident_id: uuid.UUID,
) -> Anomaly:
    """Mark the anomaly as promoted to an incident (§4.5)."""
    anomaly.status = ANOMALY_PROMOTED
    anomaly.incident_id = incident_id
    db.commit()
    db.refresh(anomaly)
    return anomaly


def trigger_detection(
    db: Session,
    workspace_id: uuid.UUID,
    *,
    threshold: float = 2.0,
    window_hours: int = 168,
) -> list[Anomaly]:
    """Run anomaly detection for a workspace and return new anomalies."""
    return run_detection(
        db, workspace_id, threshold=threshold, window_hours=window_hours,
    )
