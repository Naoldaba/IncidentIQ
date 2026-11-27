"""Agent registry — maps an agent type to its implementation (NFR-12).

Adding a new agent is a registry entry plus a module; the incident lifecycle and
orchestrator do not change (NFR-12, §7.4). Phase 4 registers the four core
specialist agents; Phase 6 adds Historical Intelligence; Phase 7 adds
Remediation and Reporting.
"""

from __future__ import annotations

from app.orchestration.agents.base import Agent
from app.orchestration.agents.correlation import CorrelationAgent
from app.orchestration.agents.historical import HistoricalIntelligenceAgent
from app.orchestration.agents.rca import RootCauseAnalysisAgent
from app.orchestration.agents.remediation import RemediationAgent
from app.orchestration.agents.reporting import ReportingAgent
from app.orchestration.agents.repository import RepositoryIntelligenceAgent
from app.orchestration.agents.triage import TriageAgent

# Instantiated once; agents are stateless (investigation state lives in the DB,
# §7.4), so a shared instance is safe.
AGENT_REGISTRY: dict[str, Agent] = {
    TriageAgent.agent_type: TriageAgent(),
    CorrelationAgent.agent_type: CorrelationAgent(),
    RepositoryIntelligenceAgent.agent_type: RepositoryIntelligenceAgent(),
    HistoricalIntelligenceAgent.agent_type: HistoricalIntelligenceAgent(),
    RootCauseAnalysisAgent.agent_type: RootCauseAnalysisAgent(),
    RemediationAgent.agent_type: RemediationAgent(),
    ReportingAgent.agent_type: ReportingAgent(),
}


def is_implemented(agent_type: str) -> bool:
    """True if ``agent_type`` has a runnable implementation this phase."""
    return agent_type in AGENT_REGISTRY


def get_agent(agent_type: str) -> Agent:
    """Return the agent implementation, or raise ``KeyError`` if unregistered."""
    return AGENT_REGISTRY[agent_type]
