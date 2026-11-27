"""Phase 5 — Risk assessment engine tests (FR-39/40, §4.7, NFR-15).

Tests cover:
  - Factor normalization (each factor's 0–100 scale)
  - Weighted scoring (deterministic, reproducible)
  - Missing-factor policies (redistribute, midpoint, zero)
  - Priority thresholds (P1–P4 mapping)
  - Config validation (weights must total 100%)
  - Override persistence and audit
  - Recalculation retaining prior assessment
  - API endpoints (GET risk, POST calculate, POST override, GET history)
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import Session

from app.models.incident import Incident, STATUS_NEW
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
    RiskAssessment,
)
from app.models.workspace import User, Workspace
from app.risk.engine import (
    RiskConfig,
    RiskConfigError,
    assess_risk,
    map_priority,
    validate_weights,
)
from app.risk.factors import (
    normalize_incident_duration,
    normalize_service_criticality,
    normalize_user_impact,
)
from app.risk.service import (
    calculate_risk,
    get_assessment_history,
    get_latest_assessment,
    override_priority,
)

from tests.conftest import auth_header, register


# --- Test helpers -------------------------------------------------------------

DEFAULT_WEIGHTS = {
    FACTOR_SERVICE_CRITICALITY: 25,
    FACTOR_USER_IMPACT: 25,
    FACTOR_ERROR_RATE: 20,
    FACTOR_AVAILABILITY_IMPACT: 15,
    FACTOR_INCIDENT_DURATION: 10,
    FACTOR_DEPENDENCY_IMPACT: 5,
}

DEFAULT_THRESHOLDS = {"P1": 85, "P2": 65, "P3": 40}


def _config(**overrides) -> RiskConfig:
    return RiskConfig(
        weights=overrides.get("weights", dict(DEFAULT_WEIGHTS)),
        thresholds=overrides.get("thresholds", dict(DEFAULT_THRESHOLDS)),
        missing_data_policy=overrides.get("missing_data_policy", MISSING_POLICY_REDISTRIBUTE),
        version=overrides.get("version", "1.0.0"),
    )


def _all_factors(value: float) -> dict[str, float | None]:
    return {f: value for f in RISK_FACTORS}


def _make_workspace(db: Session) -> Workspace:
    ws = Workspace(name="Test Workspace")
    db.add(ws)
    db.flush()
    return ws


def _make_user(db: Session, workspace: Workspace) -> User:
    from app.security.passwords import hash_password
    user = User(
        workspace_id=workspace.id,
        email="risk-test@example.com",
        name="Risk Tester",
        hashed_password=hash_password("test1234!"),
    )
    db.add(user)
    db.flush()
    return user


def _make_incident(db: Session, workspace: Workspace, **kwargs) -> Incident:
    now = datetime.now(timezone.utc)
    incident = Incident(
        workspace_id=workspace.id,
        title=kwargs.get("title", "Test Incident"),
        severity=kwargs.get("severity", "medium"),
        status=kwargs.get("status", STATUS_NEW),
        service_name=kwargs.get("service_name", "test-service"),
        environment=kwargs.get("environment", "production"),
        grouping_key=kwargs.get("grouping_key", "test-key"),
        first_seen_at=kwargs.get("first_seen_at", now),
        last_seen_at=kwargs.get("last_seen_at", now),
        event_count=kwargs.get("event_count", 1),
    )
    db.add(incident)
    db.flush()
    return incident


# --- Engine unit tests --------------------------------------------------------

class TestValidateWeights:
    def test_valid_weights(self):
        validate_weights(DEFAULT_WEIGHTS)

    def test_weights_not_100_raises(self):
        bad = dict(DEFAULT_WEIGHTS)
        bad[FACTOR_SERVICE_CRITICALITY] = 30  # total = 105
        with pytest.raises(RiskConfigError, match="total 105%"):
            validate_weights(bad)

    def test_missing_factor_raises(self):
        bad = dict(DEFAULT_WEIGHTS)
        del bad[FACTOR_DEPENDENCY_IMPACT]
        with pytest.raises(RiskConfigError, match="missing for factor"):
            validate_weights(bad)

    def test_invalid_policy_raises(self):
        with pytest.raises(RiskConfigError, match="Invalid missing_data_policy"):
            _config(missing_data_policy="nonexistent")


class TestMapPriority:
    def test_p1(self):
        assert map_priority(100, DEFAULT_THRESHOLDS) == PRIORITY_P1
        assert map_priority(85, DEFAULT_THRESHOLDS) == PRIORITY_P1

    def test_p2(self):
        assert map_priority(84, DEFAULT_THRESHOLDS) == PRIORITY_P2
        assert map_priority(65, DEFAULT_THRESHOLDS) == PRIORITY_P2

    def test_p3(self):
        assert map_priority(64, DEFAULT_THRESHOLDS) == PRIORITY_P3
        assert map_priority(40, DEFAULT_THRESHOLDS) == PRIORITY_P3

    def test_p4(self):
        assert map_priority(39, DEFAULT_THRESHOLDS) == PRIORITY_P4
        assert map_priority(0, DEFAULT_THRESHOLDS) == PRIORITY_P4


class TestAssessRisk:
    def test_all_factors_max(self):
        result = assess_risk(_all_factors(100.0), _config())
        assert result.score == 100
        assert result.priority == PRIORITY_P1
        assert result.unknown_factors == []

    def test_all_factors_zero(self):
        result = assess_risk(_all_factors(0.0), _config())
        assert result.score == 0
        assert result.priority == PRIORITY_P4
        assert result.unknown_factors == []

    def test_all_factors_50(self):
        result = assess_risk(_all_factors(50.0), _config())
        assert result.score == 50
        assert result.priority == PRIORITY_P3

    def test_deterministic_reproducible(self):
        factors = {
            FACTOR_SERVICE_CRITICALITY: 75.0,
            FACTOR_USER_IMPACT: 50.0,
            FACTOR_ERROR_RATE: 60.0,
            FACTOR_AVAILABILITY_IMPACT: 80.0,
            FACTOR_INCIDENT_DURATION: 30.0,
            FACTOR_DEPENDENCY_IMPACT: 40.0,
        }
        r1 = assess_risk(factors, _config())
        r2 = assess_risk(factors, _config())
        assert r1.score == r2.score
        assert r1.priority == r2.priority
        assert r1.factor_contributions == r2.factor_contributions

    def test_weighted_sum_correct(self):
        factors = {
            FACTOR_SERVICE_CRITICALITY: 100.0,  # 25% → 25
            FACTOR_USER_IMPACT: 0.0,             # 25% → 0
            FACTOR_ERROR_RATE: 100.0,            # 20% → 20
            FACTOR_AVAILABILITY_IMPACT: 0.0,     # 15% → 0
            FACTOR_INCIDENT_DURATION: 100.0,     # 10% → 10
            FACTOR_DEPENDENCY_IMPACT: 0.0,       # 5%  → 0
        }
        result = assess_risk(factors, _config())
        assert result.score == 55  # 25 + 0 + 20 + 0 + 10 + 0
        assert result.priority == PRIORITY_P3

    def test_score_clamped_to_0_100(self):
        # Even with values outside 0–100, score stays in range.
        factors = _all_factors(150.0)
        result = assess_risk(factors, _config())
        assert 0 <= result.score <= 100

    def test_snapshots_recorded(self):
        result = assess_risk(_all_factors(50.0), _config(version="2.0.0"))
        assert result.config_version == "2.0.0"
        assert result.weights_snapshot == DEFAULT_WEIGHTS
        assert result.thresholds_snapshot == DEFAULT_THRESHOLDS


class TestMissingFactorPolicies:
    def _factors_with_unknowns(self) -> dict[str, float | None]:
        return {
            FACTOR_SERVICE_CRITICALITY: None,  # unknown
            FACTOR_USER_IMPACT: 80.0,
            FACTOR_ERROR_RATE: 60.0,
            FACTOR_AVAILABILITY_IMPACT: None,  # unknown
            FACTOR_INCIDENT_DURATION: 40.0,
            FACTOR_DEPENDENCY_IMPACT: 20.0,
        }

    def test_redistribute_policy(self):
        config = _config(missing_data_policy=MISSING_POLICY_REDISTRIBUTE)
        result = assess_risk(self._factors_with_unknowns(), config)
        assert FACTOR_SERVICE_CRITICALITY in result.unknown_factors
        assert FACTOR_AVAILABILITY_IMPACT in result.unknown_factors
        assert result.factor_values[FACTOR_SERVICE_CRITICALITY] is None
        # Score should be non-zero because known factors get redistributed weight.
        assert result.score > 0

    def test_midpoint_policy(self):
        config = _config(missing_data_policy=MISSING_POLICY_MIDPOINT)
        result = assess_risk(self._factors_with_unknowns(), config)
        assert FACTOR_SERVICE_CRITICALITY in result.unknown_factors
        # Midpoint treats unknowns as 50 — the score reflects that.
        all_known_config = _config(missing_data_policy=MISSING_POLICY_MIDPOINT)
        factors_at_50 = dict(self._factors_with_unknowns())
        factors_at_50[FACTOR_SERVICE_CRITICALITY] = 50.0
        factors_at_50[FACTOR_AVAILABILITY_IMPACT] = 50.0
        expected = assess_risk(factors_at_50, all_known_config)
        assert result.score == expected.score

    def test_zero_policy(self):
        config = _config(missing_data_policy=MISSING_POLICY_ZERO)
        result = assess_risk(self._factors_with_unknowns(), config)
        assert FACTOR_SERVICE_CRITICALITY in result.unknown_factors
        # Zero policy: unknown factors contribute 0.
        for uf in result.unknown_factors:
            assert result.factor_contributions[uf] == 0.0

    def test_all_unknown_redistribute(self):
        # Edge case: all factors unknown + redistribute → score 0.
        factors = {f: None for f in RISK_FACTORS}
        config = _config(missing_data_policy=MISSING_POLICY_REDISTRIBUTE)
        result = assess_risk(factors, config)
        assert result.score == 0
        assert len(result.unknown_factors) == len(RISK_FACTORS)


# --- Factor normalization tests -----------------------------------------------

class TestFactorNormalization:
    def test_service_criticality_tiers(self):
        from app.models.service import Service
        # We test the normalizer directly with mock-like objects.
        assert normalize_service_criticality(None) is None

    def test_user_impact_scale(self):
        assert normalize_user_impact(0) == 0.0
        assert normalize_user_impact(1) == 25.0
        assert normalize_user_impact(5) == 25.0
        assert normalize_user_impact(6) == 50.0
        assert normalize_user_impact(20) == 50.0
        assert normalize_user_impact(21) == 75.0
        assert normalize_user_impact(100) == 75.0
        assert normalize_user_impact(101) == 100.0

    def test_incident_duration_scale(self):
        now = datetime.now(timezone.utc)
        # Very recent → low score.
        assert normalize_incident_duration(now - timedelta(minutes=2)) == 10.0
        # 10 minutes ago → 30.
        assert normalize_incident_duration(now - timedelta(minutes=10)) == 30.0
        # 30 minutes ago → 50.
        assert normalize_incident_duration(now - timedelta(minutes=30)) == 50.0
        # 2 hours ago → 75.
        assert normalize_incident_duration(now - timedelta(hours=2)) == 75.0
        # 5 hours ago → 100.
        assert normalize_incident_duration(now - timedelta(hours=5)) == 100.0


# --- Service-layer tests (DB) ------------------------------------------------

class TestRiskService:
    def test_calculate_and_retrieve(self, db_session: Session):
        ws = _make_workspace(db_session)
        incident = _make_incident(db_session, ws, event_count=10)
        db_session.commit()

        assessment = calculate_risk(db_session, incident)
        assert assessment.score >= 0
        assert assessment.score <= 100
        assert assessment.priority in (PRIORITY_P1, PRIORITY_P2, PRIORITY_P3, PRIORITY_P4)
        assert assessment.config_version == "1.0.0"

        latest = get_latest_assessment(db_session, incident.id)
        assert latest is not None
        assert latest.id == assessment.id

    def test_recalculation_retains_history(self, db_session: Session):
        ws = _make_workspace(db_session)
        incident = _make_incident(db_session, ws, event_count=5)
        db_session.commit()

        a1 = calculate_risk(db_session, incident)
        # Update incident to change factors.
        incident.event_count = 150
        db_session.commit()
        a2 = calculate_risk(db_session, incident)

        history = get_assessment_history(db_session, incident.id)
        assert len(history) == 2
        ids = {h.id for h in history}
        assert a1.id in ids
        assert a2.id in ids

    def test_override_creates_new_row(self, db_session: Session):
        ws = _make_workspace(db_session)
        user = _make_user(db_session, ws)
        incident = _make_incident(db_session, ws)
        db_session.commit()

        original = calculate_risk(db_session, incident)
        override = override_priority(
            db_session,
            original,
            priority=PRIORITY_P1,
            rationale="Customer escalation",
            user_id=user.id,
        )

        assert override.id != original.id
        assert override.is_override is True
        assert override.override_priority == PRIORITY_P1
        assert override.override_rationale == "Customer escalation"
        assert override.effective_priority == PRIORITY_P1
        assert override.score == original.score  # score preserved

    def test_invalid_override_priority(self, db_session: Session):
        ws = _make_workspace(db_session)
        user = _make_user(db_session, ws)
        incident = _make_incident(db_session, ws)
        db_session.commit()

        original = calculate_risk(db_session, incident)
        with pytest.raises(ValueError, match="Invalid priority"):
            override_priority(
                db_session,
                original,
                priority="P99",
                rationale="bad",
                user_id=user.id,
            )


# --- API endpoint tests -------------------------------------------------------

class TestRiskAPI:
    def _create_incident(self, client, token):
        """Create a service + incident via the manual event pipeline and return the incident id."""
        client.post(
            "/api/services",
            headers=auth_header(token),
            json={"name": "api-svc", "environment": "production"},
        )
        event_resp = client.post(
            "/api/events",
            headers=auth_header(token),
            json={
                "title": "API Error",
                "service": "api-svc",
                "environment": "production",
            },
        )
        assert event_resp.status_code == 201, event_resp.text
        return event_resp.json()["incident_id"]

    def test_get_risk_no_assessment(self, client):
        token = register(client, email="risk-api@example.com")
        incident_id = self._create_incident(client, token)
        resp = client.get(
            f"/api/incidents/{incident_id}/risk",
            headers=auth_header(token),
        )
        assert resp.status_code == 404

    def test_calculate_risk(self, client):
        token = register(client, email="risk-calc@example.com")
        incident_id = self._create_incident(client, token)

        resp = client.post(
            f"/api/incidents/{incident_id}/risk/calculate",
            headers=auth_header(token),
        )
        assert resp.status_code == 201
        data = resp.json()
        assert "score" in data
        assert "priority" in data
        assert "factors" in data
        assert isinstance(data["factors"], list)
        assert len(data["factors"]) == 6

    def test_override_risk(self, client):
        token = register(client, email="risk-over@example.com")
        incident_id = self._create_incident(client, token)

        # First calculate.
        client.post(
            f"/api/incidents/{incident_id}/risk/calculate",
            headers=auth_header(token),
        )

        # Override.
        resp = client.post(
            f"/api/incidents/{incident_id}/risk/override",
            headers=auth_header(token),
            json={"priority": "P1", "rationale": "Major customer impacted."},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["is_override"] is True
        assert data["effective_priority"] == "P1"
        assert data["override_rationale"] == "Major customer impacted."

    def test_risk_history(self, client):
        token = register(client, email="risk-hist@example.com")
        incident_id = self._create_incident(client, token)

        # Two calculations.
        client.post(f"/api/incidents/{incident_id}/risk/calculate", headers=auth_header(token))
        client.post(f"/api/incidents/{incident_id}/risk/calculate", headers=auth_header(token))

        resp = client.get(
            f"/api/incidents/{incident_id}/risk/history",
            headers=auth_header(token),
        )
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["assessments"]) == 2

    def test_risk_config(self, client):
        token = register(client, email="risk-cfg@example.com")
        resp = client.get("/api/risk/config", headers=auth_header(token))
        assert resp.status_code == 200
        data = resp.json()
        assert data["weights"]["service_criticality"] == 25
        assert data["weights"]["user_impact"] == 25
        assert data["thresholds"]["P1"] == 85
        assert sum(data["weights"].values()) == 100

    def test_override_without_calculation_fails(self, client):
        token = register(client, email="risk-no-calc@example.com")
        incident_id = self._create_incident(client, token)

        resp = client.post(
            f"/api/incidents/{incident_id}/risk/override",
            headers=auth_header(token),
            json={"priority": "P1", "rationale": "No calculation yet."},
        )
        assert resp.status_code == 409
