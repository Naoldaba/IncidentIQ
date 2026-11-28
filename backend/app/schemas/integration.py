"""Integration settings schemas (SRS §10, §8.2, FR-36)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.integration import PROVIDERS


class IntegrationOut(BaseModel):
    """Public representation — credentials are NEVER included (NFR-01)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    provider: str
    connected_account: str | None
    permission_scope: str | None
    connection_status: str
    has_credential: bool = False
    created_at: datetime
    updated_at: datetime


class IntegrationCreate(BaseModel):
    provider: str = Field(..., max_length=32)
    connected_account: str | None = Field(default=None, max_length=255)
    credential: str | None = Field(default=None)
    permission_scope: str | None = Field(default=None, max_length=255)

    @field_validator("provider")
    @classmethod
    def _known_provider(cls, v: str) -> str:
        v = v.strip().lower()
        if v not in PROVIDERS:
            raise ValueError(f"provider must be one of {PROVIDERS}")
        return v


class IntegrationUpdate(BaseModel):
    connected_account: str | None = None
    credential: str | None = None
    clear_credential: bool = False
    permission_scope: str | None = None
    connection_status: str | None = None


class IntegrationTestResult(BaseModel):
    success: bool
    message: str
    details: dict | None = None
