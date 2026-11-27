"""Incident schemas: intake result, list/detail, timeline, status update (FR-07, FR-08, FR-37)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.incident import VALID_SEVERITIES, VALID_STATUSES
from app.schemas.event import EventResponse


class IntakeResult(BaseModel):
    """Prompt acknowledgement returned by webhook + manual intake (NFR-04).

    ``deduplicated`` is true when a repeated delivery mapped onto an existing
    event (FR-06); ``incident_created`` distinguishes a new incident from an
    event attached to an existing one (FR-07).
    """

    event_id: uuid.UUID
    incident_id: uuid.UUID
    incident_status: str
    incident_severity: str
    deduplicated: bool
    incident_created: bool


class IncidentResponse(BaseModel):
    """Incident list row (FR-37)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    service_id: uuid.UUID | None
    title: str
    description: str | None
    severity: str
    status: str
    service_name: str
    environment: str | None
    fingerprint: str | None
    first_seen_at: datetime
    last_seen_at: datetime
    event_count: int
    parent_incident_id: uuid.UUID | None
    assignee_id: uuid.UUID | None
    origin: str
    created_at: datetime
    updated_at: datetime


class TimelineEntry(BaseModel):
    """A single point on the incident timeline (SRS §10 incident detail)."""

    kind: str  # "incident_created" | "event"
    timestamp: datetime
    title: str
    detail: str | None = None
    source: str | None = None


class IncidentDetailResponse(IncidentResponse):
    """Incident detail: the incident plus its events and a derived timeline."""

    events: list[EventResponse]
    timeline: list[TimelineEntry]


class IncidentStatusUpdate(BaseModel):
    """Request a validated lifecycle transition (FR-08)."""

    status: str

    @field_validator("status")
    @classmethod
    def _known_status(cls, v: str) -> str:
        v = v.strip()
        if v not in VALID_STATUSES:
            raise ValueError(f"status must be one of {VALID_STATUSES}")
        return v


class IncidentSeverityUpdate(BaseModel):
    """Authorized manual severity override (FR-15)."""

    severity: str

    @field_validator("severity")
    @classmethod
    def _known_severity(cls, v: str) -> str:
        v = v.strip().lower()
        if v not in VALID_SEVERITIES:
            raise ValueError(f"severity must be one of {VALID_SEVERITIES}")
        return v
