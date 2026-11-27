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
class AgentRunResult:
    """What an agent returns to the runner. ``output`` is validated by the runner."""

    output: dict
    evidence: tuple[EvidenceDraft, ...] = ()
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
