"""Service catalog and dependency models (SRS §9.1, FR-02, FR-17).

A **Service** is a monitored component registered by an authorized user: name,
environment, description, and an optional repository mapping used later by the
Repository Intelligence Agent (FR-19/20). ``criticality`` is an optional operator
input that feeds the risk engine's *service criticality* factor (§4.7) in Phase 5.

A **ServiceDependency** is a directed edge (source → target) between two services
in the same workspace. The schema and manual CRUD land here in Phase 1 (per the
roadmap); traversal/analysis over the adjacency model and the service-map UI are
built in Phase 3.5 (FR-17). SRS §13 permits manual entry — no automatic discovery
is required.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, Float, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy import DateTime
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

# Optional service-criticality tiers (operator-supplied). Normalized to a 0-100
# scale by the Phase 5 risk engine; stored here as a stable label.
CRITICALITY_TIERS = ("low", "medium", "high", "critical")

# How a dependency edge came to exist (§9.1 "confidence/source"). Only manual
# entry is required for the prototype (SRS §13).
DEP_SOURCE_MANUAL = "manual"
DEP_SOURCE_IMPORTED = "imported"


class Service(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "services"
    __table_args__ = (
        UniqueConstraint("workspace_id", "name", "environment", name="uq_service_name_env"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    environment: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str | None] = mapped_column(Text(), nullable=True)

    # Optional repository mapping (FR-02). ``repo_full_name`` is the GitHub
    # ``owner/repo`` slug used by the Repository Intelligence Agent later.
    repo_full_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    repo_url: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # Optional operator-supplied criticality tier (feeds §4.7 risk factor).
    criticality: Mapped[str | None] = mapped_column(String(16), nullable=True)

    workspace: Mapped["Workspace"] = relationship()  # noqa: F821

    # Outgoing dependency edges where this service is the source.
    dependencies_out: Mapped[list["ServiceDependency"]] = relationship(
        back_populates="source_service",
        foreign_keys="ServiceDependency.source_service_id",
        cascade="all, delete-orphan",
    )


class ServiceDependency(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "service_dependencies"
    __table_args__ = (
        UniqueConstraint(
            "source_service_id",
            "target_service_id",
            "dependency_type",
            name="uq_dependency_edge",
        ),
        CheckConstraint(
            "source_service_id <> target_service_id",
            name="ck_dependency_no_self_loop",
        ),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_service_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("services.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    target_service_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("services.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # e.g. "sync-api", "async-queue", "database", "cache" — free-form label.
    dependency_type: Mapped[str] = mapped_column(String(64), nullable=False)
    # Optional confidence in [0, 1] and how the edge was recorded (§9.1).
    confidence: Mapped[float | None] = mapped_column(Float(), nullable=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default=DEP_SOURCE_MANUAL)

    effective_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    source_service: Mapped["Service"] = relationship(
        back_populates="dependencies_out",
        foreign_keys=[source_service_id],
    )
    target_service: Mapped["Service"] = relationship(foreign_keys=[target_service_id])
