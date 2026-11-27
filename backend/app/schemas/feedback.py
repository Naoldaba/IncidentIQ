"""Phase 8 feedback loop schemas (FR-44, §9.2, §10)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.feedback import VALID_FB_TYPES


class FeedbackRecordResponse(BaseModel):
    """Feedback record (FR-44, §10)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    incident_id: uuid.UUID
    investigation_id: uuid.UUID | None
    author_id: uuid.UUID
    feedback_type: str
    content: str
    status: str
    is_indexed: bool
    approved_by_user_id: uuid.UUID | None
    approved_at: datetime | None
    created_at: datetime
    updated_at: datetime


class FeedbackRecordCreate(BaseModel):
    """Create a feedback record (FR-44)."""

    incident_id: uuid.UUID
    investigation_id: uuid.UUID | None = None
    feedback_type: str = Field(default="general")
    content: str = Field(min_length=1, max_length=10000)

    @field_validator("feedback_type")
    @classmethod
    def _valid_type(cls, v: str) -> str:
        v = v.strip().lower()
        if v not in VALID_FB_TYPES:
            raise ValueError(f"feedback_type must be one of {VALID_FB_TYPES}")
        return v


class FeedbackRecordUpdate(BaseModel):
    """Update feedback content (only while in draft status)."""

    content: str | None = Field(default=None, min_length=1, max_length=10000)
    feedback_type: str | None = None

    @field_validator("feedback_type")
    @classmethod
    def _valid_type(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip().lower()
        if v not in VALID_FB_TYPES:
            raise ValueError(f"feedback_type must be one of {VALID_FB_TYPES}")
        return v
