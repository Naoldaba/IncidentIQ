"""Phase 9 anomaly detection schemas (FR-30, §4.5, §10)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class AnomalyResponse(BaseModel):
    """Anomaly record for the UI (FR-30, §10)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    service_id: uuid.UUID | None
    incident_id: uuid.UUID | None
    service_name: str
    environment: str | None
    category: str
    anomaly_score: float
    threshold: float
    baseline_mean: float
    baseline_stddev: float
    observed_value: float
    baseline_window_hours: int
    baseline_data_points: int
    status: str
    description: str | None
    detected_at: datetime | None
    created_at: datetime


class AnomalyPromoteRequest(BaseModel):
    """Promote an anomaly to an existing incident (§4.5)."""

    incident_id: uuid.UUID
