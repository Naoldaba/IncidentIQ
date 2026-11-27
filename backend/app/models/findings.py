"""Phase 4 investigation-finding models (SRS §9.1, FR-16/20/23/24/25).

The core multi-agent investigation produces three kinds of structured, scoped,
provenance-tracked findings that the backend persists on the agents' behalf —
agents never write to the database (§6.3, §6.8):

  - **IncidentRelation** — a related/duplicate/cascading link the Correlation
    Agent identifies between two incidents, with the signals and rationale that
    justify it (FR-16). Directed: ``source_incident`` relates to
    ``related_incident`` with a ``relation_type``.
  - **ChangeReference** — a commit/PR the Repository Intelligence Agent retrieved
    and judged potentially relevant to the incident (FR-19/20). It records the
    temporal/technical correlation rationale and is **never** marked as proof
    (``is_proof`` is always false) — correlation is a signal, not causation
    (§13.3).
  - **Hypothesis** — a candidate root-cause explanation the RCA Agent produced,
    with supporting evidence, contradicting evidence, and missing information, and
    a deterministic rank among competing hypotheses (FR-23/24).

All three are workspace-scoped and tied to the investigation run that produced
them, and reference ``Evidence``/source rows by id rather than duplicating raw
content (§9.2). Confidence values are **indicative only** — never calibrated
probabilities (§2.3, §6.6).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

# --- Incident relation types (FR-16) -----------------------------------------
# How two incidents relate. "duplicate" = same underlying failure; "related" =
# correlated by shared signals; "upstream"/"downstream" = a dependency-directed
# cascade (the related incident is on a service the source depends on / that
# depends on the source).
REL_DUPLICATE = "duplicate"
REL_RELATED = "related"
REL_UPSTREAM = "upstream"
REL_DOWNSTREAM = "downstream"
VALID_RELATION_TYPES = (REL_DUPLICATE, REL_RELATED, REL_UPSTREAM, REL_DOWNSTREAM)

# --- Change reference kinds (FR-19/20) ---------------------------------------
CHANGE_COMMIT = "commit"
CHANGE_PULL_REQUEST = "pull_request"
VALID_CHANGE_TYPES = (CHANGE_COMMIT, CHANGE_PULL_REQUEST)

# --- Hypothesis status (FR-23/24) --------------------------------------------
# A hypothesis is a candidate explanation, not a confirmed cause. It stays
# ``candidate`` until a human confirms it or defined verification evidence is
# recorded (§6.6, §6.8) — Phase 7 handles confirmation/resolution.
HYP_CANDIDATE = "candidate"
HYP_CONFIRMED = "confirmed"
HYP_REJECTED = "rejected"
VALID_HYPOTHESIS_STATUSES = (HYP_CANDIDATE, HYP_CONFIRMED, HYP_REJECTED)


class IncidentRelation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A correlation link between two incidents (FR-16, §9.1)."""

    __tablename__ = "incident_relations"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # The investigation run that identified this relation (provenance).
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    produced_by_task_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_tasks.id", ondelete="SET NULL"),
        nullable=True,
    )

    source_incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    related_incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    relation_type: Mapped[str] = mapped_column(String(16), nullable=False)
    # Indicative only — NOT a calibrated probability (§2.3, §6.6).
    confidence: Mapped[float | None] = mapped_column(Float(), nullable=True)
    # Which deterministic signals matched (time_proximity, shared_fingerprint,
    # shared_trace, dependency). Stored as a JSON list for the trace/UI.
    signals: Mapped[list | None] = mapped_column(JSON(), nullable=True)
    rationale: Mapped[str | None] = mapped_column(Text(), nullable=True)


class ChangeReference(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A code change the Repository Intelligence Agent linked to an incident (FR-19/20).

    Temporal/technical proximity is a **signal, not proof** (§13.3): ``is_proof``
    is always false and the rationale states the limitation explicitly.
    """

    __tablename__ = "change_references"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    produced_by_task_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_tasks.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Repository + change identity (non-secret; the token stays server-side, §8.2).
    repo_full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    change_type: Mapped[str] = mapped_column(String(16), nullable=False)
    # Commit sha or PR number as a string.
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    title: Mapped[str | None] = mapped_column(Text(), nullable=True)
    author: Mapped[str | None] = mapped_column(String(255), nullable=True)
    url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Summarized changed files (names + status), size-limited (§6.7). Never raw diffs.
    changed_files: Mapped[list | None] = mapped_column(JSON(), nullable=True)
    changed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Indicative only (§2.3, §6.6).
    confidence: Mapped[float | None] = mapped_column(Float(), nullable=True)
    signals: Mapped[list | None] = mapped_column(JSON(), nullable=True)
    correlation_rationale: Mapped[str | None] = mapped_column(Text(), nullable=True)
    # ALWAYS false: correlation is never presented as proof (FR-20, §13.3).
    is_proof: Mapped[bool] = mapped_column(Boolean(), nullable=False, default=False)


class Hypothesis(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A ranked competing root-cause hypothesis from the RCA Agent (FR-23/24)."""

    __tablename__ = "hypotheses"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    produced_by_task_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_tasks.id", ondelete="SET NULL"),
        nullable=True,
    )

    # 1 = most likely among the competing hypotheses (deterministic ranking).
    rank: Mapped[int] = mapped_column(Integer(), nullable=False, default=1)
    statement: Mapped[str] = mapped_column(Text(), nullable=False)
    rationale: Mapped[str | None] = mapped_column(Text(), nullable=True)

    # Evidence mapping (FR-24). Each is a JSON list of short strings / evidence
    # ids the UI renders distinctly (facts vs. gaps, §10).
    supporting_evidence: Mapped[list | None] = mapped_column(JSON(), nullable=True)
    contradicting_evidence: Mapped[list | None] = mapped_column(JSON(), nullable=True)
    missing_information: Mapped[list | None] = mapped_column(JSON(), nullable=True)

    # Indicative only — never a calibrated probability (§2.3, §6.6).
    confidence: Mapped[float | None] = mapped_column(Float(), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=HYP_CANDIDATE)
