"""Versioned agent I/O schemas (SRS §6.3, FR-11, NFR-11).

Agent outputs use **versioned schemas**; invalid outputs are rejected, logged, and
retried or escalated (§6.3). The ``SCHEMA_VERSION`` constant is recorded on each
``AgentTask`` for reproducibility (§6.8) and bumped when a contract changes.

Agents must distinguish observed facts, inferences, hypotheses, and
recommendations and cite evidence (§6.3). The Triage output reflects that: a
classification + severity *recommendation* (not a decision), explicit context
gaps, and the evidence ids the recommendation rests on (FR-25). Numerical
confidence is **indicative only** — never a calibrated probability (§2.3, §6.6).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.incident import VALID_SEVERITIES

# Bumped when any agent output contract in this module changes (§6.3, §6.8).
SCHEMA_VERSION = "1"


class TriageOutput(BaseModel):
    """Triage Agent result contract (FR-14, FR-15)."""

    # ``forbid`` so an agent that invents extra keys is rejected by the runner —
    # malformed output must not slip through (FR-11).
    model_config = ConfigDict(extra="forbid")

    classification: str = Field(
        description="Incident class, e.g. 'application_error' or 'unknown'."
    )
    affected_service: str | None = Field(
        default=None, description="Most likely affected service (observed)."
    )
    service_registered: bool = Field(
        description="Whether the affected service is in the catalog."
    )
    severity_recommendation: str = Field(
        description="Recommended initial severity (user may override, FR-15)."
    )
    severity_rationale: str = Field(
        description="Why this severity is recommended (symptoms cited)."
    )
    # Indicative only — not a calibrated probability (§2.3, §6.6).
    confidence_indicative: float = Field(
        ge=0.0, le=1.0, description="Indicative confidence only; NOT calibrated."
    )
    context_gaps: list[str] = Field(
        default_factory=list, description="Missing information the next agents need."
    )
    suggested_agents: list[str] = Field(
        default_factory=list, description="Specialists the orchestrator should consider."
    )
    evidence_refs: list[str] = Field(
        default_factory=list, description="Evidence ids this result is grounded in (FR-25)."
    )

    @field_validator("severity_recommendation")
    @classmethod
    def _known_severity(cls, v: str) -> str:
        # Enforced by the runner's model_validate — a bad severity is malformed
        # output and gets rejected/logged/retried (FR-11).
        if v not in VALID_SEVERITIES:
            raise ValueError(f"severity_recommendation must be one of {VALID_SEVERITIES}")
        return v
