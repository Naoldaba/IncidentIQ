"""Event schemas: manual submission + response (FR-03, FR-05, §4.3)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ManualEventCreate(BaseModel):
    """Authorized manual event entry (§4.3). Reuses the webhook pipeline.

    Only ``title`` and ``service`` are required; the rest mirror the normalized
    event fields so a manual event is as rich as a Sentry one when known.
    """

    title: str = Field(min_length=1, max_length=500)
    service: str = Field(min_length=1, max_length=200)
    environment: str | None = Field(default=None, max_length=64)
    level: str | None = Field(default=None, max_length=32)
    description: str | None = Field(default=None, max_length=10000)
    error_type: str | None = Field(default=None, max_length=255)
    error_message: str | None = Field(default=None, max_length=10000)
    fingerprint: str | None = Field(default=None, max_length=255)
    trace_id: str | None = Field(default=None, max_length=255)
    occurred_at: datetime | None = None
    # Optional idempotency key — makes a repeated manual submission a no-op
    # instead of a new event (FR-06). Omit for a distinct event each time.
    dedup_key: str | None = Field(default=None, max_length=200)


class EventResponse(BaseModel):
    """Normalized, redacted event fields safe for the browser (NFR-01, §9.2).

    The raw payload reference (``raw_payload_id``) is deliberately *not* exposed:
    raw payloads are restricted (§9.2) and surfaced only through controlled
    evidence access in later phases.
    """

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    incident_id: uuid.UUID | None
    service_id: uuid.UUID | None
    source: str
    event_type: str
    external_id: str | None
    title: str
    level: str | None
    culprit: str | None
    service_name: str
    environment: str | None
    release: str | None
    platform: str | None
    error_type: str | None
    error_message: str | None
    stack_trace: str | None
    fingerprint: str | None
    trace_id: str | None
    occurred_at: datetime
    created_at: datetime
