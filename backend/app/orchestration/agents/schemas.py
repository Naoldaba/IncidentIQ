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
SCHEMA_VERSION = "2"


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
    error_rate_severity: str | None = Field(
        default=None,
        description=(
            "Assessed error-rate severity: critical/high/medium/low. "
            "Used by the risk engine to score the error_rate factor."
        ),
    )
    availability_assessment: str | None = Field(
        default=None,
        description=(
            "Assessed availability impact: total_outage, major_degradation, "
            "partial_degradation, minor_impact, or no_impact. "
            "Used by the risk engine to score the availability_impact factor."
        ),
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


class CorrelationOutput(BaseModel):
    """Correlation Agent result contract (FR-16).

    Summarizes the related/duplicate/cascading links the agent identified; the
    full per-link detail (type, signals, rationale) is persisted as
    ``IncidentRelation`` rows the runner writes from the agent's relation drafts.
    """

    model_config = ConfigDict(extra="forbid")

    related_count: int = Field(ge=0, description="How many related incidents were found.")
    related_incident_ids: list[str] = Field(
        default_factory=list, description="Ids of the incidents judged related (FR-16)."
    )
    cascade_detected: bool = Field(
        default=False,
        description="Whether a dependency-directed (upstream/downstream) link was found.",
    )
    signals_used: list[str] = Field(
        default_factory=list, description="Which deterministic signals matched."
    )
    rationale: str = Field(description="How relatedness was determined (observed signals).")
    confidence_indicative: float = Field(
        ge=0.0, le=1.0, description="Indicative confidence only; NOT calibrated."
    )
    evidence_refs: list[str] = Field(default_factory=list)


class RepositoryOutput(BaseModel):
    """Repository Intelligence Agent result contract (FR-19/20).

    Change impact is presented as a **signal, never proof** (§13.3): the schema
    carries explicit ``limitations`` and the relevant changes are persisted as
    ``ChangeReference`` rows (``is_proof`` always false).
    """

    model_config = ConfigDict(extra="forbid")

    repo_full_name: str | None = Field(default=None)
    retrieval_mode: str = Field(
        description="How changes were retrieved: 'live', 'fixture', or 'none'."
    )
    changes_examined: int = Field(ge=0)
    relevant_change_count: int = Field(ge=0)
    relevant_external_ids: list[str] = Field(default_factory=list)
    limitations: str = Field(
        description="Why temporal/technical correlation is not proof of causation."
    )
    confidence_indicative: float = Field(ge=0.0, le=1.0)
    evidence_refs: list[str] = Field(default_factory=list)


class RCAOutput(BaseModel):
    """Root Cause Analysis Agent result contract (FR-23/24).

    The agent produces **ranked competing hypotheses** with supporting,
    contradicting, and missing evidence; the full detail is persisted as
    ``Hypothesis`` rows. A hypothesis is never a confirmed cause (§6.6, §6.8).
    """

    model_config = ConfigDict(extra="forbid")

    hypothesis_count: int = Field(ge=0)
    has_competing_hypotheses: bool = Field(
        default=False, description="True when evidence supports more than one explanation."
    )
    top_hypothesis: str | None = Field(default=None)
    ranked_statements: list[str] = Field(default_factory=list)
    uncertainty: str = Field(
        description="Explicit statement of what remains unknown (§6.6)."
    )
    confidence_indicative: float = Field(ge=0.0, le=1.0)
    evidence_refs: list[str] = Field(default_factory=list)


class HistoricalOutput(BaseModel):
    """Historical Intelligence Agent result contract (FR-21).

    Summarizes similar historical incidents retrieved via metadata filters +
    semantic similarity. Source references point to ``KnowledgeRecord`` rows.
    """

    model_config = ConfigDict(extra="forbid")

    match_count: int = Field(ge=0, description="How many similar records were found.")
    top_match_title: str | None = Field(
        default=None, description="Title of the most similar historical incident."
    )
    top_match_similarity: float | None = Field(
        default=None, ge=0.0, le=1.0, description="Indicative similarity; NOT calibrated."
    )
    matched_record_ids: list[str] = Field(
        default_factory=list, description="Knowledge record ids of the matches."
    )
    has_resolution_guidance: bool = Field(
        default=False, description="Whether any match has a recorded resolution."
    )
    retrieval_mode: str = Field(
        description="How matches were retrieved: 'search', 'fixture', or 'none'."
    )
    rationale: str = Field(description="How similarity was determined (signals cited).")
    confidence_indicative: float = Field(
        ge=0.0, le=1.0, description="Indicative confidence only; NOT calibrated."
    )
    evidence_refs: list[str] = Field(default_factory=list)


class RemediationStep(BaseModel):
    """One recommended remediation action (FR-26)."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(description="Short action title.")
    description: str = Field(description="What to do and why.")
    expected_benefit: str = Field(description="What improvement is expected.")
    risk_assessment: str = Field(description="Risk of taking this action.")
    prerequisites: list[str] = Field(default_factory=list)
    verification_steps: list[str] = Field(default_factory=list)
    rollback_considerations: str = Field(
        description="How to undo or recover if the action fails."
    )
    rank: int = Field(ge=1, description="Priority among competing recommendations.")
    confidence_indicative: float = Field(
        ge=0.0, le=1.0, description="Indicative confidence; NOT calibrated."
    )


class RemediationOutput(BaseModel):
    """Remediation Agent result contract (FR-26).

    Actionable recommendations with risk, verification, and rollback
    considerations. Production-changing actions are **excluded** (§3.3, §12).
    """

    model_config = ConfigDict(extra="forbid")

    recommendation_count: int = Field(ge=0)
    recommendations: list[RemediationStep] = Field(default_factory=list)
    has_github_issue_recommendation: bool = Field(
        default=False,
        description="Whether creating a tracking GitHub issue is recommended.",
    )
    github_issue_summary: str | None = Field(
        default=None,
        description="Proposed issue title/body if GitHub issue creation is recommended.",
    )
    limitations: str = Field(
        description="What the recommendations cannot address (§3.3)."
    )
    confidence_indicative: float = Field(ge=0.0, le=1.0)
    evidence_refs: list[str] = Field(default_factory=list)


class ReportSection(BaseModel):
    """One section of the investigation report (§6.6, §10)."""

    model_config = ConfigDict(extra="forbid")

    heading: str
    content: str
    kind: str = Field(
        description="fact | hypothesis | recommendation | note | resolution"
    )


class ReportingOutput(BaseModel):
    """Reporting Agent result contract (FR-29, §6.6).

    Structured investigation report + timeline. The postmortem draft is
    generated after resolution. The output schema per §6.6 covers: summary,
    severity + override, affected services/related incidents, evidence list,
    ranked hypotheses, relevant changes, historical matches, recommended steps
    + verification, risk score/priority breakdown, execution summary +
    skipped/errors, uncertainty explanation.
    """

    model_config = ConfigDict(extra="forbid")

    report_title: str = Field(description="Investigation report title.")
    executive_summary: str = Field(description="1–3 sentence overview.")
    sections: list[ReportSection] = Field(default_factory=list)
    timeline_summary: str = Field(description="Chronological narrative.")
    severity: str
    risk_score: int | None = Field(default=None, description="0–100 risk score.")
    risk_priority: str | None = Field(default=None, description="P1–P4.")
    affected_services: list[str] = Field(default_factory=list)
    related_incident_count: int = Field(ge=0, default=0)
    hypothesis_count: int = Field(ge=0, default=0)
    recommendation_count: int = Field(ge=0, default=0)
    uncertainty_explanation: str = Field(
        description="What remains unknown or unresolved (§6.6)."
    )
    execution_summary: str = Field(
        description="Which agents ran, skipped, or failed."
    )
    is_postmortem: bool = Field(
        default=False, description="True when this is a postmortem draft."
    )
    confidence_indicative: float = Field(ge=0.0, le=1.0)
    evidence_refs: list[str] = Field(default_factory=list)
