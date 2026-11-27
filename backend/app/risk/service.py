"""Risk assessment service — ties engine + factors + persistence (§4.7).

Provides the entry points the orchestrator and API use:
  - ``calculate_risk`` — gather factors, run the engine, persist the result
  - ``override_priority`` — apply an authorized override with audit
  - ``get_latest_assessment`` — most recent assessment for an incident
  - ``get_assessment_history`` — full history for an incident
  - ``get_risk_config`` — current configuration snapshot
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.audit import ACTOR_SYSTEM, ACTOR_USER
from app.models.incident import Incident
from app.models.risk import (
    VALID_PRIORITIES,
    RiskAssessment,
)
from app.orchestration.audit import record_audit
from app.risk.engine import RiskConfig, RiskResult, assess_risk
from app.risk.factors import gather_factors


def _build_config() -> RiskConfig:
    """Build a RiskConfig from current settings."""
    settings = get_settings()
    return RiskConfig(
        weights=settings.risk_weights,
        thresholds=settings.risk_thresholds,
        missing_data_policy=settings.risk_missing_data_policy,
        version=settings.risk_config_version,
    )


def get_risk_config() -> RiskConfig:
    return _build_config()


def calculate_risk(
    db: Session,
    incident: Incident,
    *,
    investigation_id: uuid.UUID | None = None,
    commit: bool = True,
) -> RiskAssessment:
    """Gather factors, compute the score, persist a new RiskAssessment row (FR-39).

    Each call creates a new row so the full assessment history is retained
    (§4.7, §6.4). The orchestrator calls this after triage and whenever impact
    factors change; the recalculation hook retains the prior assessment.
    """
    config = _build_config()
    factors = gather_factors(db, incident, investigation_id)
    result: RiskResult = assess_risk(factors, config)

    assessment = RiskAssessment(
        workspace_id=incident.workspace_id,
        incident_id=incident.id,
        investigation_id=investigation_id,
        score=result.score,
        factor_values=result.factor_values,
        factor_contributions=result.factor_contributions,
        unknown_factors=result.unknown_factors,
        missing_data_policy=result.missing_data_policy,
        priority=result.priority,
        config_version=result.config_version,
        weights_snapshot=result.weights_snapshot,
        thresholds_snapshot=result.thresholds_snapshot,
    )
    db.add(assessment)
    db.flush()

    record_audit(
        db,
        workspace_id=incident.workspace_id,
        actor_kind=ACTOR_SYSTEM,
        actor_label="Risk Assessment Engine",
        operation="risk.calculated",
        target_type="risk_assessment",
        target_id=assessment.id,
        correlation_id=investigation_id,
        metadata={
            "incident_id": str(incident.id),
            "score": result.score,
            "priority": result.priority,
            "unknown_factors": result.unknown_factors,
            "config_version": result.config_version,
        },
        message=(
            f"Risk score {result.score}/100 → {result.priority}. "
            f"Unknown factors: {result.unknown_factors or 'none'}."
        ),
    )

    if commit:
        db.commit()
        db.refresh(assessment)
    return assessment


def override_priority(
    db: Session,
    assessment: RiskAssessment,
    *,
    priority: str,
    rationale: str,
    user_id: uuid.UUID,
    commit: bool = True,
) -> RiskAssessment:
    """Apply an authorized priority override with full audit (FR-40, NFR-17).

    Creates a new assessment row that copies the original calculation and adds
    the override fields — the original row is never mutated.
    """
    if priority not in VALID_PRIORITIES:
        raise ValueError(f"Invalid priority '{priority}'. Must be one of {VALID_PRIORITIES}.")

    override = RiskAssessment(
        workspace_id=assessment.workspace_id,
        incident_id=assessment.incident_id,
        investigation_id=assessment.investigation_id,
        score=assessment.score,
        factor_values=assessment.factor_values,
        factor_contributions=assessment.factor_contributions,
        unknown_factors=assessment.unknown_factors,
        missing_data_policy=assessment.missing_data_policy,
        priority=assessment.priority,
        config_version=assessment.config_version,
        weights_snapshot=assessment.weights_snapshot,
        thresholds_snapshot=assessment.thresholds_snapshot,
        is_override=True,
        override_priority=priority,
        override_rationale=rationale,
        override_by_user_id=user_id,
    )
    db.add(override)
    db.flush()

    record_audit(
        db,
        workspace_id=assessment.workspace_id,
        actor_kind=ACTOR_USER,
        actor_id=str(user_id),
        actor_label="Authorized user",
        operation="risk.priority_overridden",
        target_type="risk_assessment",
        target_id=override.id,
        metadata={
            "incident_id": str(assessment.incident_id),
            "original_score": assessment.score,
            "original_priority": assessment.priority,
            "override_priority": priority,
            "rationale": rationale,
        },
        message=(
            f"Priority overridden from {assessment.priority} to {priority}. "
            f"Rationale: {rationale}"
        ),
    )

    if commit:
        db.commit()
        db.refresh(override)
    return override


def get_latest_assessment(
    db: Session, incident_id: uuid.UUID
) -> RiskAssessment | None:
    """Return the most recent risk assessment for an incident."""
    return db.scalar(
        select(RiskAssessment)
        .where(RiskAssessment.incident_id == incident_id)
        .order_by(RiskAssessment.created_at.desc())
        .limit(1)
    )


def get_assessment_history(
    db: Session, incident_id: uuid.UUID
) -> list[RiskAssessment]:
    """Return the full assessment history for an incident, newest first."""
    return list(
        db.scalars(
            select(RiskAssessment)
            .where(RiskAssessment.incident_id == incident_id)
            .order_by(RiskAssessment.created_at.desc())
        )
    )
