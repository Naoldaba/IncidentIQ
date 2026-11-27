"""Risk assessment response and request schemas (§4.7, §10, NFR-15).

These back the Risk & Priority panel UI (SRS §10): current score, P1–P4
priority, factor breakdown, unknown inputs, scoring configuration version,
and authorized override control.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class RiskFactorDetail(BaseModel):
    """One risk factor's value and weighted contribution (NFR-15 explainability)."""

    name: str
    weight_percent: int
    normalized_value: float | None = None  # None = unknown
    contribution: float = 0.0
    is_unknown: bool = False


class RiskAssessmentResponse(BaseModel):
    """Full risk assessment with breakdown for the UI panel (§10, NFR-15)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    incident_id: uuid.UUID
    investigation_id: uuid.UUID | None
    score: int
    priority: str
    effective_priority: str  # priority after override, if any
    factors: list[RiskFactorDetail]
    unknown_factors: list[str]
    missing_data_policy: str
    config_version: str
    is_override: bool
    override_priority: str | None
    override_rationale: str | None
    override_by_user_id: uuid.UUID | None
    created_at: datetime


class RiskAssessmentSummary(BaseModel):
    """Compact risk summary for incident list views."""

    score: int
    priority: str
    effective_priority: str
    is_override: bool
    unknown_factor_count: int


class RiskOverrideRequest(BaseModel):
    """Request body for an authorized priority override (FR-40)."""

    priority: str = Field(
        ..., pattern="^P[1-4]$", description="Target priority: P1, P2, P3, or P4."
    )
    rationale: str = Field(
        ..., min_length=1, max_length=1000,
        description="Why the computed priority is being overridden.",
    )


class RiskConfigResponse(BaseModel):
    """Current risk engine configuration (weights, thresholds, policy)."""

    weights: dict[str, int]
    thresholds: dict[str, int]
    missing_data_policy: str
    version: str


class RiskHistoryResponse(BaseModel):
    """List of assessments for an incident, newest first."""

    assessments: list[RiskAssessmentResponse]
