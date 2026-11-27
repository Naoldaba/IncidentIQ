"use client";

// Investigation Trace screen (SRS §10). Makes agent activity transparent: the
// orchestrator's plan (selected vs. deferred agents with reasons, §6.4), the
// execution budget (FR-13), each agent task (status, delegation rationale,
// output, retries, errors), the evidence gathered (FR-25), and the audit trail
// (FR-34, AC-16).
//
// Per §10 the UI visually distinguishes observed FACTS from AI HYPOTHESES and
// RECOMMENDATIONS, and never exposes hidden chain-of-thought or sensitive
// prompts — only concise task summaries and structured outputs.

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import {
  AgentTask,
  ApiError,
  AuditEvent,
  Evidence,
  InvestigationTrace,
  apiFetch,
} from "../../../lib/api";
import { useAuth } from "../../../lib/auth";
import { AppShell } from "../../../components/AppShell";
import {
  ChangeAnalysis,
  Hypotheses,
  RelatedIncidents,
} from "../../../components/findings";

function fmt(ts: string | null): string {
  if (!ts) return "—";
  try {
    return new Date(ts).toLocaleString();
  } catch {
    return ts;
  }
}

function invPill(status: string): string {
  return `pill inv-${status.toLowerCase().replace(/\s+/g, "-")}`;
}

function TraceContent({ id }: { id: string }) {
  const { token } = useAuth();
  const [trace, setTrace] = useState<InvestigationTrace | null>(null);
  const [audit, setAudit] = useState<AuditEvent[]>([]);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    if (!token) return;
    try {
      const data = await apiFetch<InvestigationTrace>(`/api/investigations/${id}`, {
        token,
      });
      setTrace(data);
      setError(null);
      const auditRows = await apiFetch<AuditEvent[]>(
        `/api/investigations/${id}/audit`,
        { token },
      );
      setAudit(auditRows);
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setError("Investigation not found.");
      } else {
        setError(err instanceof ApiError ? err.message : "Failed to load trace.");
      }
    }
  }, [token, id]);

  useEffect(() => {
    reload();
  }, [reload]);

  if (error) {
    return (
      <>
        <div className="page-head">
          <h1>Investigation</h1>
        </div>
        <div className="alert">{error}</div>
        <Link href="/incidents" className="btn ghost">
          ← Back to incidents
        </Link>
      </>
    );
  }

  if (!trace) {
    return (
      <section className="panel">
        <p className="muted">Loading…</p>
      </section>
    );
  }

  return (
    <>
      <div className="page-head">
        <div>
          <Link href={`/incidents/${trace.incident_id}`} className="link sm">
            ← Incident
          </Link>
          <h1>Investigation run #{trace.run_number}</h1>
          <p className="sub">
            <span className={invPill(trace.status)}>{trace.status}</span>{" "}
            <span className="muted sm">created {fmt(trace.created_at)}</span>
          </p>
        </div>
      </div>

      <div className="legend" aria-hidden>
        <span className="kind fact">Observed fact</span>
        <span className="kind hypothesis">AI hypothesis</span>
        <span className="kind recommendation">Recommendation</span>
      </div>

      {trace.final_summary && (
        <section className="panel">
          <h2>Summary</h2>
          <p className="muted">{trace.final_summary}</p>
        </section>
      )}

      <Plan trace={trace} />
      <Budgets trace={trace} />

      <section className="panel">
        <h2>Agent tasks ({trace.tasks.length})</h2>
        {trace.tasks.length === 0 && (
          <p className="muted">No tasks yet — planning may still be in progress.</p>
        )}
        {trace.tasks.map((t) => (
          <TaskCard key={t.id} task={t} />
        ))}
      </section>

      <Hypotheses items={trace.hypotheses} />
      <RelatedIncidents items={trace.related_incidents} />
      <ChangeAnalysis items={trace.change_references} />
      <EvidenceList evidence={trace.evidence} />
      <AuditTrail rows={audit} />
    </>
  );
}

function Plan({ trace }: { trace: InvestigationTrace }) {
  const plan = trace.plan;
  if (!plan) return null;
  const skipped = plan.skipped ?? plan.deferred ?? [];
  return (
    <section className="panel">
      <h2>Delegation plan</h2>
      <p className="muted sm">
        The orchestrator dynamically selects agents from triage output, available
        integrations, and service metadata — recording selected and skipped agents,
        each with a reason (§6.4, FR-10).
      </p>
      {(plan.selected ?? []).map((s) => (
        <div className="row" key={`sel-${s.agent_type}`}>
          <span>
            <span className="pill sm">{s.agent_type}</span>{" "}
            <span className="kind fact">selected</span>
          </span>
          <span className="muted sm">{s.reason}</span>
        </div>
      ))}
      {skipped.map((d) => (
        <div className="row" key={`skip-${d.agent_type}`}>
          <span>
            <span className="pill sm">{d.agent_type}</span>{" "}
            <span className="kind note">skipped</span>
          </span>
          <span className="muted sm">{d.reason}</span>
        </div>
      ))}
    </section>
  );
}

function Meter({ used, limit }: { used: number; limit: number }) {
  const pct = limit > 0 ? Math.min(100, Math.round((used / limit) * 100)) : 0;
  const over = used >= limit && limit > 0;
  return (
    <div className={`meter${over ? " over" : ""}`}>
      <span style={{ width: `${pct}%` }} />
    </div>
  );
}

function Budgets({ trace }: { trace: InvestigationTrace }) {
  const rows: { label: string; used: number; limit: number }[] = [
    { label: "Iterations", used: trace.iterations_used, limit: trace.max_iterations },
    { label: "Model calls", used: trace.model_calls_used, limit: trace.max_model_calls },
    { label: "Tool calls", used: trace.tool_calls_used, limit: trace.max_tool_calls },
  ];
  return (
    <section className="panel">
      <h2>Execution budget (FR-13)</h2>
      <p className="muted sm">
        Bounded per investigation so a run cannot loop or spend unboundedly.
      </p>
      {rows.map((r) => (
        <div key={r.label} style={{ marginTop: 10 }}>
          <div className="row" style={{ border: "none", padding: 0 }}>
            <span>{r.label}</span>
            <span className="muted sm">
              {r.used} / {r.limit}
            </span>
          </div>
          <Meter used={r.used} limit={r.limit} />
        </div>
      ))}
      <div className="row" style={{ marginTop: 10 }}>
        <span>Max wall-clock</span>
        <span className="muted sm">{trace.max_duration_seconds}s</span>
      </div>
    </section>
  );
}

function TaskCard({ task }: { task: AgentTask }) {
  return (
    <article className="task-card">
      <div className="task-head">
        <strong>{task.agent_type}</strong>
        <span className={`pill sm task-${task.status}`}>{task.status}</span>
        {task.schema_version && (
          <span className="pill sm">schema v{task.schema_version}</span>
        )}
        {task.retry_count > 0 && (
          <span className="pill sm">
            retries {task.retry_count}/{task.max_retries}
          </span>
        )}
        {task.duration_ms != null && (
          <span className="muted sm">{task.duration_ms} ms</span>
        )}
      </div>
      {task.delegation_reason && (
        <div className="muted sm" style={{ marginTop: 6 }}>
          <span className="kind note">why</span> {task.delegation_reason}
        </div>
      )}
      {task.error_details && (
        <div className="alert" style={{ marginTop: 8 }}>
          {task.error_details}
        </div>
      )}
      {task.agent_type === "triage" && task.output_data && (
        <TriageOutput output={task.output_data} />
      )}
      {task.output_data && task.agent_type !== "triage" && (
        <SpecialistOutput agentType={task.agent_type} output={task.output_data} />
      )}
    </article>
  );
}

// Compact, honest summary of a specialist agent's structured output. The rich
// detail (hypotheses, related incidents, changes) renders in its own panel; this
// gives the per-task at-a-glance result in the trace.
function SpecialistOutput({
  agentType,
  output,
}: {
  agentType: string;
  output: Record<string, unknown>;
}) {
  const rows: { label: string; value: string }[] = [];
  if (agentType === "correlation") {
    rows.push({ label: "related incidents", value: String(output.related_count ?? 0) });
    rows.push({
      label: "cascade",
      value: output.cascade_detected ? "dependency cascade detected" : "none",
    });
    if (Array.isArray(output.signals_used) && output.signals_used.length > 0)
      rows.push({ label: "signals", value: (output.signals_used as string[]).join(", ") });
  } else if (agentType === "repository") {
    rows.push({ label: "retrieval", value: String(output.retrieval_mode ?? "none") });
    rows.push({ label: "changes examined", value: String(output.changes_examined ?? 0) });
    rows.push({
      label: "potentially relevant",
      value: String(output.relevant_change_count ?? 0),
    });
  } else if (agentType === "rca") {
    rows.push({ label: "hypotheses", value: String(output.hypothesis_count ?? 0) });
    rows.push({
      label: "competing",
      value: output.has_competing_hypotheses ? "yes" : "no",
    });
  }
  const rationale =
    (output.rationale as string) ||
    (output.limitations as string) ||
    (output.uncertainty as string) ||
    "";
  return (
    <div style={{ marginTop: 10 }}>
      {rows.map((r) => (
        <div className="row" key={r.label} style={{ border: "none", padding: "2px 0" }}>
          <span className="muted sm">{r.label}</span>
          <span className="sm">{r.value}</span>
        </div>
      ))}
      {rationale && (
        <div className="muted sm" style={{ marginTop: 6 }}>
          {rationale}
        </div>
      )}
    </div>
  );
}

function TriageOutput({ output }: { output: Record<string, unknown> }) {
  const classification = String(output.classification ?? "unknown");
  const severity = String(output.severity_recommendation ?? "—");
  const rationale = String(output.severity_rationale ?? "");
  const confidence = Number(output.confidence_indicative ?? 0);
  const gaps = Array.isArray(output.context_gaps) ? (output.context_gaps as string[]) : [];
  const suggested = Array.isArray(output.suggested_agents)
    ? (output.suggested_agents as string[])
    : [];
  const refs = Array.isArray(output.evidence_refs)
    ? (output.evidence_refs as string[])
    : [];

  return (
    <div style={{ marginTop: 10 }}>
      <div className="row">
        <span>
          <span className="kind hypothesis">classification</span> {classification}
        </span>
      </div>
      <div className="row">
        <span>
          <span className="kind recommendation">severity</span> {severity}
        </span>
        <span className="muted sm">
          confidence {(confidence * 100).toFixed(0)}% (indicative only)
        </span>
      </div>
      {rationale && <div className="muted sm">{rationale}</div>}
      {gaps.length > 0 && (
        <div style={{ marginTop: 8 }}>
          <span className="kind note">context gaps</span>
          <ul className="muted sm" style={{ margin: "6px 0 0 18px" }}>
            {gaps.map((g, i) => (
              <li key={i}>{g}</li>
            ))}
          </ul>
        </div>
      )}
      {suggested.length > 0 && (
        <div className="muted sm" style={{ marginTop: 8 }}>
          suggested next:{" "}
          {suggested.map((a) => (
            <span key={a} className="pill sm">
              {a}
            </span>
          ))}
        </div>
      )}
      {refs.length > 0 && (
        <div className="muted sm" style={{ marginTop: 6 }}>
          grounded in {refs.length} evidence record(s) (FR-25)
        </div>
      )}
    </div>
  );
}

function EvidenceList({ evidence }: { evidence: Evidence[] }) {
  return (
    <section className="panel">
      <h2>
        Evidence ({evidence.length}) <span className="kind fact">observed</span>
      </h2>
      {evidence.length === 0 && <p className="muted">No evidence gathered yet.</p>}
      {evidence.map((e) => (
        <div key={e.id} className="row">
          <span>
            <span className="pill sm">{e.source_type}</span>{" "}
            {e.content_summary ?? e.source_reference}
          </span>
          {e.relevance_rationale && (
            <span className="muted sm">{e.relevance_rationale}</span>
          )}
        </div>
      ))}
    </section>
  );
}

function AuditTrail({ rows }: { rows: AuditEvent[] }) {
  if (rows.length === 0) return null;
  return (
    <section className="panel">
      <h2>Audit trail (FR-34)</h2>
      <table className="table">
        <thead>
          <tr>
            <th>Time</th>
            <th>Actor</th>
            <th>Operation</th>
            <th>Outcome</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td className="muted sm">{fmt(r.created_at)}</td>
              <td className="sm">{r.actor_label ?? r.actor_kind}</td>
              <td className="sm mono">{r.operation}</td>
              <td>
                <span className="pill sm">{r.outcome}</span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

export default function InvestigationTracePage() {
  const params = useParams();
  const id = Array.isArray(params.id) ? params.id[0] : (params.id as string);
  return (
    <AppShell>
      <TraceContent id={id} />
    </AppShell>
  );
}
