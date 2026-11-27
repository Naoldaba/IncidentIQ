"""Service dependency schemas (FR-17, §9.1).

Phase 1 covers manual CRUD over the adjacency model. Traversal/analysis and the
service-map UI come in Phase 3.5.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.service import DEP_SOURCE_IMPORTED, DEP_SOURCE_MANUAL

_VALID_SOURCES = {DEP_SOURCE_MANUAL, DEP_SOURCE_IMPORTED}


class DependencyCreate(BaseModel):
    source_service_id: uuid.UUID
    target_service_id: uuid.UUID
    dependency_type: str = Field(min_length=1, max_length=64)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    source: str = Field(default=DEP_SOURCE_MANUAL)
    effective_from: datetime | None = None
    effective_to: datetime | None = None

    @field_validator("source")
    @classmethod
    def _validate_source(cls, v: str) -> str:
        v = v.strip().lower()
        if v not in _VALID_SOURCES:
            raise ValueError(f"source must be one of {sorted(_VALID_SOURCES)}")
        return v

    @model_validator(mode="after")
    def _no_self_loop(self) -> "DependencyCreate":
        if self.source_service_id == self.target_service_id:
            raise ValueError("a service cannot depend on itself")
        if (
            self.effective_from is not None
            and self.effective_to is not None
            and self.effective_to < self.effective_from
        ):
            raise ValueError("effective_to must not be before effective_from")
        return self


class DependencyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    source_service_id: uuid.UUID
    target_service_id: uuid.UUID
    dependency_type: str
    confidence: float | None
    source: str
    effective_from: datetime | None
    effective_to: datetime | None
    created_at: datetime
