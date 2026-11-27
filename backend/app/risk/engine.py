"""Deterministic Risk Assessment Engine (SRS §4.7, FR-39/40, NFR-15).

Non-LLM, reproducible. Computes an integer 0–100 risk score from normalized
factors with configurable weights, maps it to P1–P4, and handles missing data
per a configurable policy. The engine never silently treats an unavailable
factor as zero (§4.7).

Usage:
    from app.risk.engine import assess_risk
    result = assess_risk(factors, config)
    # result.score, result.priority, result.factor_contributions, ...
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.models.risk import (
    FACTOR_AVAILABILITY_IMPACT,
    FACTOR_DEPENDENCY_IMPACT,
    FACTOR_ERROR_RATE,
    FACTOR_INCIDENT_DURATION,
    FACTOR_SERVICE_CRITICALITY,
    FACTOR_USER_IMPACT,
    MISSING_POLICY_MIDPOINT,
    MISSING_POLICY_REDISTRIBUTE,
    MISSING_POLICY_ZERO,
    PRIORITY_P1,
    PRIORITY_P2,
    PRIORITY_P3,
    PRIORITY_P4,
    RISK_FACTORS,
    VALID_MISSING_POLICIES,
)


class RiskConfigError(ValueError):
    """Raised when risk configuration is invalid (e.g. weights don't total 100)."""


@dataclass(frozen=True)
class RiskConfig:
    """Snapshot of the risk configuration used for one calculation (NFR-15)."""

    weights: dict[str, int]
    thresholds: dict[str, int]  # P1/P2/P3 lower bounds
    missing_data_policy: str
    version: str

    def __post_init__(self) -> None:
        validate_weights(self.weights)
        if self.missing_data_policy not in VALID_MISSING_POLICIES:
            raise RiskConfigError(
                f"Invalid missing_data_policy '{self.missing_data_policy}'. "
                f"Must be one of {VALID_MISSING_POLICIES}."
            )


@dataclass(frozen=True)
class RiskResult:
    """The output of one risk calculation."""

    score: int  # 0–100
    priority: str  # P1–P4
    factor_values: dict[str, float | None]  # normalized 0–100 each, None = unknown
    factor_contributions: dict[str, float]  # weighted contribution to the score
    unknown_factors: list[str]
    missing_data_policy: str
    config_version: str
    weights_snapshot: dict[str, int]
    thresholds_snapshot: dict[str, int]


def validate_weights(weights: dict[str, int]) -> None:
    """Raise if weights don't cover all factors or don't total 100 (§4.7)."""
    for factor in RISK_FACTORS:
        if factor not in weights:
            raise RiskConfigError(f"Weight missing for factor '{factor}'.")
    total = sum(weights[f] for f in RISK_FACTORS)
    if total != 100:
        raise RiskConfigError(
            f"Configured weights total {total}%, must be exactly 100%."
        )


def map_priority(score: int, thresholds: dict[str, int]) -> str:
    """Map a 0–100 score to a P1–P4 priority (§4.7)."""
    if score >= thresholds.get("P1", 85):
        return PRIORITY_P1
    if score >= thresholds.get("P2", 65):
        return PRIORITY_P2
    if score >= thresholds.get("P3", 40):
        return PRIORITY_P3
    return PRIORITY_P4


def assess_risk(
    factors: dict[str, float | None],
    config: RiskConfig,
) -> RiskResult:
    """Compute a deterministic risk score from normalized factors (FR-39).

    Each factor value should be normalized to 0–100 by the caller. A ``None``
    value marks the factor as unknown — the configured missing-data policy
    determines how it is handled.

    Returns a :class:`RiskResult` with the score, priority, and full breakdown.
    """
    unknown: list[str] = []
    known_values: dict[str, float] = {}

    for factor in RISK_FACTORS:
        value = factors.get(factor)
        if value is None:
            unknown.append(factor)
        else:
            known_values[factor] = max(0.0, min(100.0, float(value)))

    # Apply missing-data policy.
    effective_values: dict[str, float] = dict(known_values)
    effective_weights: dict[str, float] = {
        f: float(config.weights[f]) for f in RISK_FACTORS
    }

    if config.missing_data_policy == MISSING_POLICY_REDISTRIBUTE:
        # Redistribute unknown factors' weight proportionally to known factors.
        if unknown:
            total_known_weight = sum(effective_weights[f] for f in known_values)
            if total_known_weight > 0:
                unknown_weight = sum(effective_weights[f] for f in unknown)
                for f in known_values:
                    effective_weights[f] += (
                        unknown_weight * effective_weights[f] / total_known_weight
                    )
            for f in unknown:
                effective_weights[f] = 0.0
                effective_values[f] = 0.0

    elif config.missing_data_policy == MISSING_POLICY_MIDPOINT:
        for f in unknown:
            effective_values[f] = 50.0

    elif config.missing_data_policy == MISSING_POLICY_ZERO:
        for f in unknown:
            effective_values[f] = 0.0

    # Compute weighted sum.
    contributions: dict[str, float] = {}
    raw_score = 0.0
    for factor in RISK_FACTORS:
        weight_pct = effective_weights[factor] / 100.0
        value = effective_values.get(factor, 0.0)
        contribution = value * weight_pct
        contributions[factor] = round(contribution, 2)
        raw_score += contribution

    score = max(0, min(100, round(raw_score)))

    # Build the factor_values output — None for unknown.
    factor_values_out: dict[str, float | None] = {}
    for factor in RISK_FACTORS:
        if factor in unknown:
            factor_values_out[factor] = None
        else:
            factor_values_out[factor] = known_values[factor]

    return RiskResult(
        score=score,
        priority=map_priority(score, config.thresholds),
        factor_values=factor_values_out,
        factor_contributions=contributions,
        unknown_factors=unknown,
        missing_data_policy=config.missing_data_policy,
        config_version=config.version,
        weights_snapshot=dict(config.weights),
        thresholds_snapshot=dict(config.thresholds),
    )
