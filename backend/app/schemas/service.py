"""Service catalog schemas (FR-02)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.service import CRITICALITY_TIERS


class ServiceBase(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    environment: str = Field(min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=5000)
    repo_full_name: str | None = Field(default=None, max_length=255)
    repo_url: str | None = Field(default=None, max_length=500)
    criticality: str | None = Field(default=None)

    @field_validator("criticality")
    @classmethod
    def _validate_criticality(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        v = v.strip().lower()
        if v not in CRITICALITY_TIERS:
            raise ValueError(f"criticality must be one of {CRITICALITY_TIERS}")
        return v

    @field_validator("name", "environment")
    @classmethod
    def _strip_required(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be blank")
        return v


class ServiceCreate(ServiceBase):
    pass


class ServiceUpdate(BaseModel):
    """All fields optional — only provided fields are changed (PATCH semantics)."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    environment: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=5000)
    repo_full_name: str | None = Field(default=None, max_length=255)
    repo_url: str | None = Field(default=None, max_length=500)
    criticality: str | None = Field(default=None)

    @field_validator("criticality")
    @classmethod
    def _validate_criticality(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        v = v.strip().lower()
        if v not in CRITICALITY_TIERS:
            raise ValueError(f"criticality must be one of {CRITICALITY_TIERS}")
        return v


class ServiceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    environment: str
    description: str | None
    repo_full_name: str | None
    repo_url: str | None
    criticality: str | None
    created_at: datetime
    updated_at: datetime
