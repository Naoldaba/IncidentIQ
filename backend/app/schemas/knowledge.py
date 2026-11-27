"""Knowledge record response and request schemas (SRS §10, FR-21/22, §9.2).

Only approved records are indexed into retrieval (FR-22, FR-44). The response
schemas never expose raw embeddings — only the metadata and content fields that
the Knowledge Base and incident detail screens need.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class KnowledgeRecordResponse(BaseModel):
    """A knowledge record visible in the Knowledge Base UI (§10)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    source_incident_id: uuid.UUID
    investigation_id: uuid.UUID | None
    status: str
    title: str
    summary: str
    root_cause: str | None
    resolution: str | None
    lessons_learned: str | None
    service_name: str
    environment: str | None
    severity: str
    incident_type: str | None
    tags: list[str] | None
    source_event_count: int | None
    source_resolved_at: datetime | None
    approved_by_user_id: uuid.UUID | None
    approved_at: datetime | None
    has_embedding: bool = False
    created_at: datetime
    updated_at: datetime


class KnowledgeRecordCreate(BaseModel):
    """Manual creation of a knowledge record from a resolved incident."""

    source_incident_id: uuid.UUID
    title: str | None = None
    summary: str | None = None
    root_cause: str | None = None
    resolution: str | None = None
    lessons_learned: str | None = None
    tags: list[str] | None = None


class KnowledgeRecordUpdate(BaseModel):
    """Update content fields before or after approval."""

    title: str | None = None
    summary: str | None = None
    root_cause: str | None = None
    resolution: str | None = None
    lessons_learned: str | None = None
    tags: list[str] | None = None


class SimilarRecordResponse(BaseModel):
    """A similar knowledge record returned by the search endpoint (FR-21)."""

    record: KnowledgeRecordResponse
    similarity: float = Field(ge=0.0, le=1.0, description="Indicative only; NOT calibrated.")


class KnowledgeSearchRequest(BaseModel):
    """Parameters for semantic + metadata search."""

    query: str = Field(min_length=1, max_length=2000)
    service_name: str | None = None
    environment: str | None = None
    severity: str | None = None
    limit: int = Field(default=10, ge=1, le=50)
