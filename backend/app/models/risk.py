"""Risk assessment model (SRS §9.1, §4.7, FR-39/40, NFR-15).

A **RiskAssessment** is a deterministic, reproducible, non-LLM calculation
that maps an incident's impact factors to an integer score (0–100) and a
configurable P1–P4 priority. The engine runs after initial triage and
whenever material impact information changes (§4.7); each calculation is a
new row so the history is fully retained and auditable (NFR-17).

Factor weights (default, configurable, must total 100%):
  service_criticality 25%, user_impact 25%, error_rate 20%,
  availability_impact 15%, incident_duration 10%, dependency_impact 5%.

Each factor is normalized to a 0–100 scale, weighted, summed, and rounded.
An unavailable factor is recorded as **unknown** and handled per the
configured missing-data policy — never silently treated as zero (§4.7).

An authorized user may **override** the mapped priority; the original score,
factor values, config version, rationale, and override are retained in audit
history (FR-40, NFR-17).
"""

from __future__ import annotations

import uuid

from sqlalchemy import (
    JSON,
    Boolean,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

# --- Priority levels (§4.7) --------------------------------------------------
PRIORITY_P1 = "P1"
PRIORITY_P2 = "P2"
PRIORITY_P3 = "P3"
PRIORITY_P4 = "P4"
VALID_PRIORITIES = (PRIORITY_P1, PRIORITY_P2, PRIORITY_P3, PRIORITY_P4)

# --- Missing-data policies (§4.7) --------------------------------------------
# How the engine handles an unavailable factor.
MISSING_POLICY_REDISTRIBUTE = "redistribute"  # redistribute weight to known factors
MISSING_POLICY_MIDPOINT = "midpoint"  # treat as 50 (neutral midpoint)
MISSING_POLICY_ZERO = "zero"  # treat as 0 — explicit opt-in, not silent
VALID_MISSING_POLICIES = (
    MISSING_POLICY_REDISTRIBUTE,
    MISSING_POLICY_MIDPOINT,
    MISSING_POLICY_ZERO,
)

# --- Risk factor names (§4.7) ------------------------------------------------
FACTOR_SERVICE_CRITICALITY = "service_criticality"
FACTOR_USER_IMPACT = "user_impact"
FACTOR_ERROR_RATE = "error_rate"
FACTOR_AVAILABILITY_IMPACT = "availability_impact"
FACTOR_INCIDENT_DURATION = "incident_duration"
FACTOR_DEPENDENCY_IMPACT = "dependency_impact"

RISK_FACTORS = (
    FACTOR_SERVICE_CRITICALITY,
    FACTOR_USER_IMPACT,
    FACTOR_ERROR_RATE,
    FACTOR_AVAILABILITY_IMPACT,
    FACTOR_INCIDENT_DURATION,
    FACTOR_DEPENDENCY_IMPACT,
)


class RiskAssessment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One deterministic risk calculation for an incident (FR-39/40, §4.7)."""

    __tablename__ = "risk_assessments"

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
        index=True,
    )

    # Computed integer score 0–100.
    score: Mapped[int] = mapped_column(Integer(), nullable=False)

    # Individual factor values (normalized 0–100 each) and their weighted
    # contributions to the final score. Stored as JSON dicts keyed by factor
    # name so the UI can render the breakdown (NFR-15).
    factor_values: Mapped[dict] = mapped_column(JSON(), nullable=False)
    factor_contributions: Mapped[dict] = mapped_column(JSON(), nullable=False)
    # Factors that were unavailable and handled per missing-data policy.
    unknown_factors: Mapped[list] = mapped_column(JSON(), nullable=False, default=list)

    # The missing-data policy that was applied to this calculation.
    missing_data_policy: Mapped[str] = mapped_column(String(32), nullable=False)

    # Mapped priority from the score.
    priority: Mapped[str] = mapped_column(String(4), nullable=False)

    # The weights and threshold configuration version used for this calculation.
    # Stored so a historical assessment is fully reproducible (NFR-15).
    config_version: Mapped[str] = mapped_column(String(64), nullable=False)
    weights_snapshot: Mapped[dict] = mapped_column(JSON(), nullable=False)
    thresholds_snapshot: Mapped[dict] = mapped_column(JSON(), nullable=False)

    # --- Override (FR-40) -----------------------------------------------------
    # True when an authorized user overrode the computed priority.
    is_override: Mapped[bool] = mapped_column(Boolean(), nullable=False, default=False)
    override_priority: Mapped[str | None] = mapped_column(String(4), nullable=True)
    override_rationale: Mapped[str | None] = mapped_column(Text(), nullable=True)
    override_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    @property
    def effective_priority(self) -> str:
        """The priority in effect: the override if set, otherwise the computed one."""
        if self.is_override and self.override_priority:
            return self.override_priority
        return self.priority
