"""Correlation Agent (SRS §6.2, §7.2, FR-16).

Identifies incidents related to the one under investigation — duplicates,
correlated failures, and dependency-directed cascades — using the deterministic
correlation engine over the scoped candidate incidents in the context (FR-12).
It emits ``RelationDraft``s the runner persists as ``IncidentRelation`` rows
(agents never write to the DB, §6.3) and evidence citing each related incident
(FR-25). Deterministic (no model call) so the core loop runs without a paid
provider (§8.1) and the result is reproducible (§6.8).

Correlation is a **signal, not proof** of a shared cause — the rationale says so
and confidence is indicative only (§2.3, §6.6).
"""

from __future__ import annotations

from app.correlation.engine import correlate
from app.models.findings import REL_DOWNSTREAM, REL_UPSTREAM
from app.models.investigation import AGENT_CORRELATION
from app.orchestration.agents.base import (
    AgentRunResult,
    EvidenceDraft,
    RelationDraft,
)
from app.orchestration.agents.schemas import SCHEMA_VERSION, CorrelationOutput
from app.orchestration.context import InvestigationContext


class CorrelationAgent:
    """Deterministic correlation over the scoped candidate incidents."""

    agent_type = AGENT_CORRELATION
    schema_version = SCHEMA_VERSION
    output_model = CorrelationOutput

    def run(self, context: InvestigationContext) -> AgentRunResult:
        incident = context.incident

        incident_fingerprint = incident.fingerprint or next(
            (e.fingerprint for e in context.events if e.fingerprint), None
        )
        incident_trace_ids = {e.trace_id for e in context.events if e.trace_id}

        dependency_services: set[str] = set()
        dependent_services: set[str] = set()
        if context.dependencies is not None:
            dependency_services = {r.service_name for r in context.dependencies.dependencies}
            dependent_services = {r.service_name for r in context.dependencies.dependents}

        last_seen = max(
            (e.occurred_at for e in context.events if e.occurred_at), default=None
        )

        findings = correlate(
            incident_fingerprint=incident_fingerprint,
            incident_trace_ids=incident_trace_ids,
            incident_service=incident.service_name,
            incident_environment=incident.environment,
            incident_last_seen=last_seen,
            dependency_services=dependency_services,
            dependent_services=dependent_services,
            candidates=context.candidate_incidents,
        )

        relations = tuple(
            RelationDraft(
                related_incident_id=f.related_incident_id,
                relation_type=f.relation_type,
                confidence=f.confidence,
                signals=f.signals,
                rationale=f.rationale,
            )
            for f in findings
        )
        evidence = tuple(
            EvidenceDraft(
                source_type="incident",
                source_reference=f.related_incident_id,
                content_summary=f.rationale,
                relevance_rationale=f"Related incident ({f.relation_type}).",
                redaction_status="none",
            )
            for f in findings
        )

        cascade_detected = any(
            f.relation_type in (REL_UPSTREAM, REL_DOWNSTREAM) for f in findings
        )
        signals_used = sorted({s for f in findings for s in f.signals})
        top_confidence = max((f.confidence for f in findings), default=0.0)

        if findings:
            rationale = (
                f"Identified {len(findings)} related incident(s) using "
                f"{', '.join(signals_used)}. Correlation is a signal, not proof."
            )
        else:
            rationale = (
                "No related incidents found among candidates using shared fingerprints, "
                "trace ids, or dependency relationships."
            )

        output = CorrelationOutput(
            related_count=len(findings),
            related_incident_ids=[f.related_incident_id for f in findings],
            cascade_detected=cascade_detected,
            signals_used=signals_used,
            rationale=rationale,
            confidence_indicative=round(top_confidence, 2),
            evidence_refs=[],  # backfilled by the runner from persisted evidence
        )

        return AgentRunResult(
            output=output.model_dump(),
            evidence=evidence,
            relations=relations,
            model_calls=0,
            summary=(
                f"Correlation found {len(findings)} related incident(s)"
                + (" including a dependency cascade." if cascade_detected else ".")
            ),
        )
