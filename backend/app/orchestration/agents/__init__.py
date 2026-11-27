"""Specialist agent implementations and the shared agent contract (SRS §6.2/§6.3).

Every agent accepts **validated structured input** and returns **schema-validated
output** with task status and evidence references (FR-11). Agents access only a
scoped shared investigation context (FR-12) and hold no secrets or DB access
(§6.7). Phase 3 ships the contract plus a deterministic stub Triage agent that
proves the end-to-end async loop; richer agents arrive in Phases 4–7.
"""

from __future__ import annotations

from app.orchestration.agents.base import (
    Agent,
    AgentRunResult,
    EvidenceDraft,
    FollowUpSuggestion,
    OutputSchemaError,
)
from app.orchestration.agents.registry import (
    AGENT_REGISTRY,
    get_agent,
    is_implemented,
)

__all__ = [
    "Agent",
    "AgentRunResult",
    "EvidenceDraft",
    "FollowUpSuggestion",
    "OutputSchemaError",
    "AGENT_REGISTRY",
    "get_agent",
    "is_implemented",
]
