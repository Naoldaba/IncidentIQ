"""The agent contract (SRS §6.2, §6.3, FR-11, FR-12, FR-25).

An ``Agent`` is a pure analytical component: given a scoped, read-only
``InvestigationContext`` (FR-12), it returns an ``AgentRunResult`` carrying

  - ``output`` — a plain dict that MUST validate against the agent's versioned
    ``output_model`` (§6.3, FR-11). The runner performs that validation and
    rejects/logs/retries invalid output — the agent cannot self-certify.
  - ``evidence`` — drafts of ``Evidence`` the agent grounds its claims in (FR-25).
    Material factual claims must reference evidence (the stub attaches event
    evidence); otherwise evidence is explicitly marked unavailable.
  - ``follow_up`` — suggested specialist agents + reasons (dynamic delegation
    input, §6.4). Suggestions are advisory; the orchestrator decides (§6.1).
  - ``tool_requests`` — tool calls the agent *proposes*. These are untrusted
    proposals evaluated by the backend policy layer before any execution (§6.7).
  - ``model_calls`` — how many model calls the agent made, for budget accounting
    (FR-13). The deterministic stub reports 0.

Agents raise no side effects: they never touch the database, secrets, the
network, or the filesystem. The runner owns all persistence and authority.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from pydantic import BaseModel

from app.orchestration.context import InvestigationContext


class OutputSchemaError(ValueError):
    """Raised when an agent's output fails its versioned schema (FR-11)."""


@dataclass(frozen=True)
class EvidenceDraft:
    """An evidence record an agent asks the runner to persist (FR-25, §9.2)."""

    source_type: str
    source_reference: str
    content_summary: str | None = None
    relevance_rationale: str | None = None
    redaction_status: str = "none"


@dataclass(frozen=True)
class RelationDraft:
    """An incident relation the Correlation Agent found (FR-16).

    The runner persists it as an ``IncidentRelation`` row. ``related_incident_id``
    is an incident id the agent read from its scoped candidate set.
    """

    related_incident_id: str
    relation_type: str
    confidence: float | None = None
    signals: tuple[str, ...] = ()
    rationale: str | None = None


@dataclass(frozen=True)
class ChangeRefDraft:
    """A code change the Repository Intelligence Agent linked to the incident (FR-20).

    The runner persists it as a ``ChangeReference``. Correlation is a signal, never
    proof (§13.3) — the runner always stores ``is_proof=False``.
    """

    repo_full_name: str
    change_type: str
    external_id: str
    title: str | None = None
    author: str | None = None
    url: str | None = None
    changed_files: tuple[dict, ...] = ()
    changed_at: str | None = None
    confidence: float | None = None
    signals: tuple[str, ...] = ()
    correlation_rationale: str | None = None


@dataclass(frozen=True)
class HypothesisDraft:
    """A ranked root-cause hypothesis the RCA Agent produced (FR-23/24).

    The runner persists it as a ``Hypothesis``. Rank 1 = most likely among the
    competing hypotheses.
    """

    rank: int
    statement: str
    rationale: str | None = None
    supporting_evidence: tuple[str, ...] = ()
    contradicting_evidence: tuple[str, ...] = ()
    missing_information: tuple[str, ...] = ()
    confidence: float | None = None


@dataclass(frozen=True)
class FollowUpSuggestion:
    """A specialist the agent suggests the orchestrator consider next (§6.4)."""

    agent_type: str
    reason: str


@dataclass(frozen=True)
class ToolRequest:
    """A tool call proposed by an agent — untrusted until policy-approved (§6.7)."""

    tool_name: str
    arguments: dict = field(default_factory=dict)
    rationale: str | None = None


@dataclass(frozen=True)
class RemediationDraft:
    """A remediation recommendation the Remediation Agent produced (FR-26).

    The runner persists it as a ``RemediationPlan`` row.
    """

    title: str
    description: str
    expected_benefit: str | None = None
    risk_assessment: str | None = None
    prerequisites: tuple[str, ...] = ()
    verification_steps: tuple[str, ...] = ()
    rollback_considerations: str | None = None
    rank: int = 1
    confidence: float | None = None


@dataclass(frozen=True)
class AgentRunResult:
    """What an agent returns to the runner. ``output`` is validated by the runner.

    Besides ``evidence`` (FR-25), specialist agents may return typed domain-finding
    drafts the runner persists on their behalf (agents never write to the DB,
    §6.3): ``relations`` (Correlation → ``IncidentRelation``), ``change_refs``
    (Repository → ``ChangeReference``), ``hypotheses`` (RCA → ``Hypothesis``),
    and ``remediations`` (Remediation → ``RemediationPlan``).
    """

    output: dict
    evidence: tuple[EvidenceDraft, ...] = ()
    relations: tuple[RelationDraft, ...] = ()
    change_refs: tuple[ChangeRefDraft, ...] = ()
    hypotheses: tuple[HypothesisDraft, ...] = ()
    remediations: tuple[RemediationDraft, ...] = ()
    follow_up: tuple[FollowUpSuggestion, ...] = ()
    tool_requests: tuple[ToolRequest, ...] = ()
    model_calls: int = 0
    summary: str | None = None


@runtime_checkable
class Agent(Protocol):
    """Structural contract every specialist agent satisfies (§6.2)."""

    agent_type: str
    schema_version: str
    output_model: type[BaseModel]

    def run(self, context: InvestigationContext) -> AgentRunResult:
        """Perform the bounded analytical task and return a structured result."""
        ...


def validate_output(agent: Agent, output: dict) -> BaseModel:
    """Validate ``output`` against the agent's versioned schema (FR-11).

    Raises ``OutputSchemaError`` on any mismatch so the runner can reject + log +
    retry/escalate (§6.3). Returns the parsed model on success.
    """
    try:
        return agent.output_model.model_validate(output)
    except Exception as exc:  # pydantic ValidationError and anything malformed
        raise OutputSchemaError(
            f"{agent.agent_type} output failed schema v{agent.schema_version}: {exc}"
        ) from exc
