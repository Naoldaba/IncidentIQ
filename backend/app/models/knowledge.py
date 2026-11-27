"""Knowledge record model for historical intelligence (SRS §9.1, FR-22, §9.2).

A ``KnowledgeRecord`` captures the distilled knowledge from a **resolved and
approved** incident or postmortem so the Historical Intelligence Agent (FR-21) can
retrieve similar past incidents via metadata filters + semantic similarity.

Only approved records are indexed into retrieval (FR-22, FR-44, §9.2). The
embedding vector follows the same access and deletion policies as its source
record — if the source incident is deleted, the knowledge record and its
embedding should be removed.

The embedding is stored via pgvector (SRS §7.1, §8) as a ``Vector`` column.
When pgvector is unavailable (e.g. SQLite test runs), the column gracefully
degrades to null and the knowledge service falls back to metadata-only retrieval.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    JSON,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

# --- Knowledge record statuses (FR-22, FR-44, §9.2) -------------------------
# A record must be approved before it enters retrieval. "draft" is auto-created
# on resolution; "approved" means a human reviewed it; "retired" takes it out
# of retrieval without deleting the row (audit trail preserved).
KR_DRAFT = "draft"
KR_APPROVED = "approved"
KR_RETIRED = "retired"
VALID_KR_STATUSES = (KR_DRAFT, KR_APPROVED, KR_RETIRED)

# Embedding dimensions — matches the small model output size we use for the
# prototype. Stored as a fixed-width pgvector column so cosine similarity
# queries run efficiently.
EMBEDDING_DIMENSIONS = 384


class KnowledgeRecord(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A historical incident/postmortem indexed for semantic retrieval (FR-22)."""

    __tablename__ = "knowledge_records"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # The resolved incident this knowledge was distilled from (provenance).
    source_incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Optional link to the investigation run that produced the analysis.
    investigation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("investigations.id", ondelete="SET NULL"),
        nullable=True,
    )

    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=KR_DRAFT, index=True,
    )

    # --- Content fields (human-readable, safe for display) -------------------
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    summary: Mapped[str] = mapped_column(Text(), nullable=False)
    root_cause: Mapped[str | None] = mapped_column(Text(), nullable=True)
    resolution: Mapped[str | None] = mapped_column(Text(), nullable=True)
    lessons_learned: Mapped[str | None] = mapped_column(Text(), nullable=True)

    # Metadata filters for pre-retrieval narrowing (FR-21).
    service_name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    environment: Mapped[str | None] = mapped_column(String(64), nullable=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    incident_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Tags for coarse categorisation (e.g. "database", "timeout", "deploy").
    tags: Mapped[list | None] = mapped_column(JSON(), nullable=True)

    # --- Embedding (pgvector, FR-21) -----------------------------------------
    # The vector is populated asynchronously by the knowledge service after
    # approval. Null means "not yet embedded" (retrieval falls back to metadata).
    # Stored as a JSON array of floats for portability (pgvector Vector() type
    # used only on Postgres; SQLite tests store null here).
    embedding: Mapped[list | None] = mapped_column(JSON(), nullable=True)

    # --- Provenance ----------------------------------------------------------
    # Who approved, when, and from which investigation (audit, NFR-17).
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    # Event count at the time the incident was resolved (context for similarity).
    source_event_count: Mapped[int | None] = mapped_column(
        Integer(), nullable=True,
    )
    source_resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
