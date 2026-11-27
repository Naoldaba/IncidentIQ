"""Risk assessment API endpoints (SRS §4.7, §10, FR-39/40, NFR-15).

All endpoints are authenticated and workspace-scoped (§12). The risk panel
shows the current score, P1–P4 priority, factor breakdown, unknown inputs,
config version, and an authorized override control.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession
from app.models.incident import Incident
from app.models.risk import RiskAssessment, RISK_FACTORS
from app.models.workspace import User
from app.risk.service import (
    calculate_risk,
    get_assessment_history,
    get_latest_assessment,
    get_risk_config,
    override_priority,
)
from app.schemas.risk import (
    RiskAssessmentResponse,
    RiskAssessmentSummary,
    RiskConfigResponse,
    RiskFactorDetail,
    RiskHistoryResponse,
    RiskOverrideRequest,
)

router = APIRouter(prefix="/api", tags=["risk"])


def _get_owned_incident(db: DbSession, current_user: User, incident_id: uuid.UUID) -> Incident:
    incident = db.get(Incident, incident_id)
    if incident is None or incident.workspace_id != current_user.workspace_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found.")
    return incident


def _assessment_to_response(assessment: RiskAssessment) -> RiskAssessmentResponse:
    """Convert a RiskAssessment row to its API response with factor details."""
    config = get_risk_config()
    factors = []
    for factor_name in RISK_FACTORS:
        value = assessment.factor_values.get(factor_name)
        contribution = assessment.factor_contributions.get(factor_name, 0.0)
        weight = assessment.weights_snapshot.get(factor_name, 0)
        factors.append(
            RiskFactorDetail(
                name=factor_name,
                weight_percent=weight,
                normalized_value=value,
                contribution=contribution,
                is_unknown=factor_name in assessment.unknown_factors,
            )
        )
    return RiskAssessmentResponse(
        id=assessment.id,
        incident_id=assessment.incident_id,
        investigation_id=assessment.investigation_id,
        score=assessment.score,
        priority=assessment.priority,
        effective_priority=assessment.effective_priority,
        factors=factors,
        unknown_factors=assessment.unknown_factors,
        missing_data_policy=assessment.missing_data_policy,
        config_version=assessment.config_version,
        is_override=assessment.is_override,
        override_priority=assessment.override_priority,
        override_rationale=assessment.override_rationale,
        override_by_user_id=assessment.override_by_user_id,
        created_at=assessment.created_at,
    )


@router.get(
    "/incidents/{incident_id}/risk",
    response_model=RiskAssessmentResponse,
)
def get_incident_risk(
    incident_id: uuid.UUID, current_user: CurrentUser, db: DbSession
) -> RiskAssessmentResponse:
    """Return the latest risk assessment for an incident (§10, NFR-15)."""
    incident = _get_owned_incident(db, current_user, incident_id)
    assessment = get_latest_assessment(db, incident.id)
    if assessment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No risk assessment yet for this incident.",
        )
    return _assessment_to_response(assessment)


@router.post(
    "/incidents/{incident_id}/risk/calculate",
    response_model=RiskAssessmentResponse,
    status_code=status.HTTP_201_CREATED,
)
def trigger_risk_calculation(
    incident_id: uuid.UUID, current_user: CurrentUser, db: DbSession
) -> RiskAssessmentResponse:
    """Manually trigger a risk (re)calculation for an incident."""
    incident = _get_owned_incident(db, current_user, incident_id)
    assessment = calculate_risk(db, incident)
    return _assessment_to_response(assessment)


@router.post(
    "/incidents/{incident_id}/risk/override",
    response_model=RiskAssessmentResponse,
    status_code=status.HTTP_201_CREATED,
)
def apply_risk_override(
    incident_id: uuid.UUID,
    payload: RiskOverrideRequest,
    current_user: CurrentUser,
    db: DbSession,
) -> RiskAssessmentResponse:
    """Override the computed priority with an authorized human decision (FR-40).

    The original score, factor values, and config version are retained. The
    override is recorded in the audit history with the user, rationale, and
    timestamp (NFR-17).
    """
    incident = _get_owned_incident(db, current_user, incident_id)
    latest = get_latest_assessment(db, incident.id)
    if latest is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot override — no risk assessment exists yet. Trigger a calculation first.",
        )
    override = override_priority(
        db,
        latest,
        priority=payload.priority,
        rationale=payload.rationale,
        user_id=current_user.id,
    )
    return _assessment_to_response(override)


@router.get(
    "/incidents/{incident_id}/risk/history",
    response_model=RiskHistoryResponse,
)
def get_risk_history(
    incident_id: uuid.UUID, current_user: CurrentUser, db: DbSession
) -> RiskHistoryResponse:
    """Full risk assessment history for an incident, newest first (§4.7)."""
    incident = _get_owned_incident(db, current_user, incident_id)
    assessments = get_assessment_history(db, incident.id)
    return RiskHistoryResponse(
        assessments=[_assessment_to_response(a) for a in assessments]
    )


@router.get(
    "/risk/config",
    response_model=RiskConfigResponse,
)
def get_current_risk_config(current_user: CurrentUser) -> RiskConfigResponse:
    """Return the current risk engine configuration (weights, thresholds, policy)."""
    config = get_risk_config()
    return RiskConfigResponse(
        weights=config.weights,
        thresholds=config.thresholds,
        missing_data_policy=config.missing_data_policy,
        version=config.version,
    )
