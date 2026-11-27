"""Phase 8 feedback record model (SRS §9.1, FR-44, §9.2).

Captures user corrections, confirmed root causes, and resolution outcomes.
Only **approved** records are indexed into historical retrieval — the feedback
loop never silently adds unapproved knowledge (FR-44, AC-21). Approved records
preserve traceable source incident references and can be retired or corrected
after approval.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

# --- Feedback record statuses (FR-44, §9.2) ----------------------------------
FB_DRAFT = "draft"
FB_APPROVED = "approved"
FB_RETIRED = "retired"
VALID_FB_STATUSES = (FB_DRAFT, FB_APPROVED, FB_RETIRED)

# --- Feedback types -----------------------------------------------------------
FB_TYPE_CORRECTION = "correction"
FB_TYPE_ROOT_CAUSE = "confirmed_root_cause"
FB_TYPE_RESOLUTION = "resolution_outcome"
FB_TYPE_GENERAL = "general"
VALID_FB_TYPES = (
    FB_TYPE_CORRECTION,
    FB_TYPE_ROOT_CAUSE,
    FB_TYPE_RESOLUTION,
    FB_TYPE_GENERAL,
)


class FeedbackRecord(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """User feedback, corrections, and confirmed outcomes (FR-44, §9.2)."""

    __tablename__ = "feedback_records"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    investigation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("investigations.id", ondelete="SET NULL"),
        nullable=True,
    )

    author_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=False,
    )

    feedback_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default=FB_TYPE_GENERAL, index=True,
    )
    content: Mapped[str] = mapped_column(Text(), nullable=False)

    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=FB_DRAFT, index=True,
    )

    is_indexed: Mapped[bool] = mapped_column(
        nullable=False, default=False,
    )

    # Approval provenance (NFR-17).
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
