"""Phase 8 notification schemas (FR-33/42/43, §10)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.notification import VALID_CHANNELS, VALID_KINDS


class NotificationResponse(BaseModel):
    """Notification delivery record (FR-33, §10)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    incident_id: uuid.UUID | None
    investigation_id: uuid.UUID | None
    action_id: uuid.UUID | None
    channel: str
    kind: str
    recipient: str
    subject: str | None
    body: str
    delivery_status: str
    retry_count: int
    max_retries: int
    delivery_error: str | None
    provider_message_id: str | None
    sent_at: datetime | None
    created_at: datetime


class NotificationSendRequest(BaseModel):
    """Manually trigger a notification (FR-33)."""

    incident_id: uuid.UUID | None = None
    investigation_id: uuid.UUID | None = None
    action_id: uuid.UUID | None = None
    channel: str
    kind: str = "incident_status"
    recipient: str = Field(min_length=1, max_length=500)
    subject: str | None = None
    body: str = Field(min_length=1, max_length=10000)

    @field_validator("channel")
    @classmethod
    def _valid_channel(cls, v: str) -> str:
        v = v.strip().lower()
        if v not in VALID_CHANNELS:
            raise ValueError(f"channel must be one of {VALID_CHANNELS}")
        return v

    @field_validator("kind")
    @classmethod
    def _valid_kind(cls, v: str) -> str:
        v = v.strip().lower()
        if v not in VALID_KINDS:
            raise ValueError(f"kind must be one of {VALID_KINDS}")
        return v


class NotificationPreferences(BaseModel):
    """Workspace notification preferences (§10)."""

    slack_enabled: bool = False
    slack_channel: str | None = None
    email_enabled: bool = False
    email_recipients: list[str] = Field(default_factory=list)
    notify_on_new_incident: bool = True
    notify_on_status_change: bool = True
    notify_on_investigation_complete: bool = True
    notify_on_approval_request: bool = True
    notify_on_action_outcome: bool = True
