"""Phase 8 metrics/alert signal schemas (FR-41, §10)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.alert_signal import VALID_ALERT_SEVERITIES


class AlertSignalResponse(BaseModel):
    """Normalized alert signal record (FR-41, §10)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    service_id: uuid.UUID | None
    incident_id: uuid.UUID | None
    source: str
    source_id: str | None
    alert_name: str
    severity: str
    description: str | None
    metric_name: str | None
    metric_value: float | None
    threshold: float | None
    status: str
    service_name: str | None
    environment: str | None
    occurred_at: datetime | None
    created_at: datetime


class AlertWebhookPayload(BaseModel):
    """Inbound alert webhook payload (provider-neutral, FR-41).

    The webhook interface accepts a minimal normalized shape. The adapter
    normalizes provider-specific payloads before persisting.
    """

    source: str = Field(min_length=1, max_length=64)
    source_id: str | None = None
    alert_name: str = Field(min_length=1, max_length=500)
    severity: str = Field(default="info")
    description: str | None = None
    metric_name: str | None = None
    metric_value: float | None = None
    threshold: float | None = None
    service_name: str | None = None
    environment: str | None = None
    occurred_at: datetime | None = None
    raw_payload: dict | None = None

    @field_validator("severity")
    @classmethod
    def _valid_severity(cls, v: str) -> str:
        v = v.strip().lower()
        if v not in VALID_ALERT_SEVERITIES:
            raise ValueError(f"severity must be one of {VALID_ALERT_SEVERITIES}")
        return v


class AlertAssociateRequest(BaseModel):
    """Associate an alert signal with a service or incident."""

    service_id: uuid.UUID | None = None
    incident_id: uuid.UUID | None = None
