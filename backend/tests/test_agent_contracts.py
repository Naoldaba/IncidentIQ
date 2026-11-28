"""Agent contract tests (Phase 10, SRS §14.1).

Verifies that every registered agent satisfies the structural contract
(§6.2, FR-11) and that its output validates against its versioned schema.
Tests also cover malformed output rejection, missing evidence refs, and
the protocol guarantees.
"""

from __future__ import annotations

import uuid

import pytest

from app.orchestration.agents.base import (
    Agent,
    AgentRunResult,
    EvidenceDraft,
    OutputSchemaError,
    validate_output,
)
from app.orchestration.agents.registry import AGENT_REGISTRY
from app.orchestration.agents.schemas import (
    SCHEMA_VERSION,
    CorrelationOutput,
    HistoricalOutput,
    RCAOutput,
    RemediationOutput,
    ReportingOutput,
    RepositoryOutput,
    TriageOutput,
)
from app.orchestration.context import (
    DependencyContext,
    EventView,
    EvidenceView,
    IncidentView,
    InvestigationContext,
    TaskResultView,
)


def _make_context(
    *,
    service_registered: bool = True,
    events: tuple | None = None,
    evidence: tuple = (),
    prior_results: tuple = (),
    dependencies: DependencyContext | None = None,
) -> InvestigationContext:
    """Build a minimal InvestigationContext for agent testing."""
    if events is None:
        events = (
            EventView(
                id=str(uuid.uuid4()),
                title="TestError: something broke",
                level="error",
                service_name="test-svc",
                environment="production",
                error_type="TestError",
                error_message="something broke",
                fingerprint="test-fp",
                trace_id="trace-aaa",
                occurred_at="2026-01-15T12:00:00+00:00",
            ),
        )
    return InvestigationContext(
        investigation_id=str(uuid.uuid4()),
        workspace_id=str(uuid.uuid4()),
        incident=IncidentView(
            id=str(uuid.uuid4()),
            title="TestError: something broke",
            description="Test incident",
            severity="high",
            status="investigating",
            service_name="test-svc",
            environment="production",
            service_registered=service_registered,
            event_count=len(events),
            fingerprint="test-fp",
        ),
        events=events,
        evidence=evidence,
        prior_results=prior_results,
        dependencies=dependencies,
    )


# ---------------------------------------------------------------------------
# Structural protocol tests
# ---------------------------------------------------------------------------
class TestAgentProtocol:
    """Every registered agent satisfies the Agent protocol (§6.2)."""

    @pytest.mark.parametrize("agent_type", list(AGENT_REGISTRY.keys()))
    def test_agent_satisfies_protocol(self, agent_type: str):
        agent = AGENT_REGISTRY[agent_type]
        assert isinstance(agent, Agent), f"{agent_type} does not satisfy the Agent protocol"

    @pytest.mark.parametrize("agent_type", list(AGENT_REGISTRY.keys()))
    def test_agent_has_required_attributes(self, agent_type: str):
        agent = AGENT_REGISTRY[agent_type]
        assert hasattr(agent, "agent_type")
        assert hasattr(agent, "schema_version")
        assert hasattr(agent, "output_model")
        assert hasattr(agent, "run")
        assert agent.agent_type == agent_type

    @pytest.mark.parametrize("agent_type", list(AGENT_REGISTRY.keys()))
    def test_agent_schema_version_is_set(self, agent_type: str):
        agent = AGENT_REGISTRY[agent_type]
        assert agent.schema_version == SCHEMA_VERSION


# ---------------------------------------------------------------------------
# Output schema validation (FR-11)
# ---------------------------------------------------------------------------
class TestOutputValidation:
    """validate_output rejects malformed output (FR-11)."""

    def test_valid_triage_output_accepted(self):
        from app.orchestration.agents.triage import TriageAgent

        agent = TriageAgent()
        output = TriageOutput(
            classification="application_error",
            affected_service="test-svc",
            service_registered=True,
            severity_recommendation="high",
            severity_rationale="Observed error-level events.",
            confidence_indicative=0.7,
            context_gaps=[],
            suggested_agents=["rca"],
            evidence_refs=[],
        )
        result = validate_output(agent, output.model_dump())
        assert isinstance(result, TriageOutput)

    def test_triage_extra_field_rejected(self):
        """Extra keys in output are rejected (extra='forbid')."""
        from app.orchestration.agents.triage import TriageAgent

        agent = TriageAgent()
        output = {
            "classification": "application_error",
            "affected_service": "test-svc",
            "service_registered": True,
            "severity_recommendation": "high",
            "severity_rationale": "test",
            "confidence_indicative": 0.7,
            "context_gaps": [],
            "suggested_agents": [],
            "evidence_refs": [],
            "secret_field": "should_not_be_here",
        }
        with pytest.raises(OutputSchemaError):
            validate_output(agent, output)

    def test_triage_missing_required_field_rejected(self):
        from app.orchestration.agents.triage import TriageAgent

        agent = TriageAgent()
        output = {
            "classification": "application_error",
            # missing severity_recommendation and others
        }
        with pytest.raises(OutputSchemaError):
            validate_output(agent, output)

    def test_triage_invalid_severity_rejected(self):
        from app.orchestration.agents.triage import TriageAgent

        agent = TriageAgent()
        output = TriageOutput(
            classification="application_error",
            affected_service="test-svc",
            service_registered=True,
            severity_recommendation="high",
            severity_rationale="test",
            confidence_indicative=0.7,
        ).model_dump()
        output["severity_recommendation"] = "SUPER_CRITICAL"
        with pytest.raises(OutputSchemaError):
            validate_output(agent, output)

    def test_confidence_out_of_range_rejected(self):
        """Confidence must be 0.0–1.0 (§2.3)."""
        from app.orchestration.agents.triage import TriageAgent

        agent = TriageAgent()
        output = TriageOutput(
            classification="application_error",
            affected_service="test-svc",
            service_registered=True,
            severity_recommendation="high",
            severity_rationale="test",
            confidence_indicative=0.7,
        ).model_dump()
        output["confidence_indicative"] = 1.5
        with pytest.raises(OutputSchemaError):
            validate_output(agent, output)

    @pytest.mark.parametrize(
        "agent_type,bad_output",
        [
            ("correlation", {"related_count": "not_a_number"}),
            ("repository", {"changes_examined": -1}),
            ("rca", {}),
            ("remediation", {}),
            ("reporting", {}),
        ],
    )
    def test_malformed_output_rejected_per_agent(self, agent_type, bad_output):
        agent = AGENT_REGISTRY[agent_type]
        with pytest.raises(OutputSchemaError):
            validate_output(agent, bad_output)


# ---------------------------------------------------------------------------
# Agent run correctness
# ---------------------------------------------------------------------------
class TestTriageAgent:
    def test_produces_valid_output(self):
        from app.orchestration.agents.triage import TriageAgent

        agent = TriageAgent()
        ctx = _make_context()
        result = agent.run(ctx)
        assert isinstance(result, AgentRunResult)
        validate_output(agent, result.output)

    def test_evidence_cites_events(self):
        """Material findings reference stored evidence (FR-25)."""
        from app.orchestration.agents.triage import TriageAgent

        agent = TriageAgent()
        ctx = _make_context()
        result = agent.run(ctx)
        assert len(result.evidence) == len(ctx.events)
        for draft in result.evidence:
            assert draft.source_type == "event"
            assert draft.source_reference  # not empty

    def test_model_calls_zero(self):
        """Deterministic stub uses no model calls (§8.1)."""
        from app.orchestration.agents.triage import TriageAgent

        agent = TriageAgent()
        result = agent.run(_make_context())
        assert result.model_calls == 0

    def test_severity_from_critical_level(self):
        from app.orchestration.agents.triage import TriageAgent

        events = (
            EventView(
                id=str(uuid.uuid4()),
                title="Fatal: OOM killed",
                level="fatal",
                service_name="test-svc",
                environment="production",
                error_type="RuntimeError",
                error_message="OOM",
                fingerprint="oom",
                trace_id=None,
                occurred_at="2026-01-15T12:00:00+00:00",
            ),
        )
        agent = TriageAgent()
        result = agent.run(_make_context(events=events))
        assert result.output["severity_recommendation"] == "critical"

    def test_unregistered_service_noted_in_gaps(self):
        from app.orchestration.agents.triage import TriageAgent

        agent = TriageAgent()
        result = agent.run(_make_context(service_registered=False))
        gaps = result.output["context_gaps"]
        assert any("not registered" in g for g in gaps)


class TestCorrelationAgent:
    def test_produces_valid_output_no_candidates(self):
        from app.orchestration.agents.correlation import CorrelationAgent

        agent = CorrelationAgent()
        result = agent.run(_make_context())
        validate_output(agent, result.output)
        assert result.output["related_count"] == 0

    def test_model_calls_zero(self):
        from app.orchestration.agents.correlation import CorrelationAgent

        result = CorrelationAgent().run(_make_context())
        assert result.model_calls == 0


class TestRCAAgent:
    def test_produces_valid_output(self):
        from app.orchestration.agents.rca import RootCauseAnalysisAgent

        agent = RootCauseAnalysisAgent()
        result = agent.run(_make_context())
        validate_output(agent, result.output)

    def test_produces_hypotheses(self):
        from app.orchestration.agents.rca import RootCauseAnalysisAgent

        result = RootCauseAnalysisAgent().run(_make_context())
        assert result.output["hypothesis_count"] >= 1
        assert len(result.hypotheses) >= 1

    def test_hypotheses_are_ranked(self):
        from app.orchestration.agents.rca import RootCauseAnalysisAgent

        result = RootCauseAnalysisAgent().run(_make_context())
        ranks = [h.rank for h in result.hypotheses]
        assert ranks == sorted(ranks)
        assert ranks[0] == 1

    def test_uncertainty_stated(self):
        """Uncertainty is explicit (§6.6)."""
        from app.orchestration.agents.rca import RootCauseAnalysisAgent

        result = RootCauseAnalysisAgent().run(_make_context())
        assert result.output["uncertainty"]
        assert "not" in result.output["uncertainty"].lower() or "candidate" in result.output["uncertainty"].lower()

    def test_model_calls_zero(self):
        from app.orchestration.agents.rca import RootCauseAnalysisAgent

        result = RootCauseAnalysisAgent().run(_make_context())
        assert result.model_calls == 0


class TestRemediationAgent:
    def test_produces_valid_output(self):
        from app.orchestration.agents.remediation import RemediationAgent

        agent = RemediationAgent()
        result = agent.run(_make_context())
        validate_output(agent, result.output)

    def test_recommendations_have_risk_and_verification(self):
        """FR-26: recommendations carry risk + verification."""
        from app.orchestration.agents.remediation import RemediationAgent

        result = RemediationAgent().run(_make_context())
        for rec in result.output["recommendations"]:
            assert rec["risk_assessment"]
            assert rec["verification_steps"]
            assert rec["rollback_considerations"]

    def test_limitations_exclude_production_actions(self):
        """§3.3: production-changing actions are excluded."""
        from app.orchestration.agents.remediation import RemediationAgent

        result = RemediationAgent().run(_make_context())
        assert "production-changing" in result.output["limitations"].lower()

    def test_suggests_reporting_follow_up(self):
        from app.orchestration.agents.remediation import RemediationAgent

        result = RemediationAgent().run(_make_context())
        types = [f.agent_type for f in result.follow_up]
        assert "reporting" in types


class TestReportingAgent:
    def test_produces_valid_output(self):
        from app.orchestration.agents.reporting import ReportingAgent

        agent = ReportingAgent()
        result = agent.run(_make_context())
        validate_output(agent, result.output)

    def test_report_has_sections(self):
        from app.orchestration.agents.reporting import ReportingAgent

        result = ReportingAgent().run(_make_context())
        assert result.output["sections"]
        kinds = {s["kind"] for s in result.output["sections"]}
        assert kinds  # at least one fact/hypothesis/recommendation kind

    def test_distinguishes_facts_hypotheses_recommendations(self):
        """§10: UI/report must distinguish fact vs hypothesis vs recommendation."""
        from app.orchestration.agents.reporting import ReportingAgent

        # Give the agent some prior results so it has material to report
        triage_result = TaskResultView(
            task_id=str(uuid.uuid4()),
            agent_type="triage",
            output_data={
                "classification": "application_error",
                "severity_recommendation": "high",
                "severity_rationale": "error level events",
                "confidence_indicative": 0.7,
            },
        )
        rca_result = TaskResultView(
            task_id=str(uuid.uuid4()),
            agent_type="rca",
            output_data={
                "hypothesis_count": 2,
                "has_competing_hypotheses": True,
                "top_hypothesis": "Code change regression",
                "ranked_statements": ["Code change regression", "Transient failure"],
                "uncertainty": "Not confirmed",
                "confidence_indicative": 0.6,
            },
        )
        ctx = _make_context(prior_results=(triage_result, rca_result))
        result = ReportingAgent().run(ctx)
        kinds = {s["kind"] for s in result.output["sections"]}
        assert "fact" in kinds or "hypothesis" in kinds


class TestRepositoryAgent:
    def test_produces_valid_output_no_repo(self):
        from app.orchestration.agents.repository import RepositoryIntelligenceAgent

        agent = RepositoryIntelligenceAgent()
        result = agent.run(_make_context())
        validate_output(agent, result.output)
        assert result.output["retrieval_mode"] == "none"

    def test_model_calls_zero(self):
        from app.orchestration.agents.repository import RepositoryIntelligenceAgent

        result = RepositoryIntelligenceAgent().run(_make_context())
        assert result.model_calls == 0


class TestHistoricalAgent:
    def test_produces_valid_output_no_matches(self):
        from app.orchestration.agents.historical import HistoricalIntelligenceAgent

        agent = HistoricalIntelligenceAgent()
        result = agent.run(_make_context())
        validate_output(agent, result.output)
        assert result.output["match_count"] == 0
