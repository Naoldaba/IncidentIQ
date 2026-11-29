// Response & reporting components. The UI distinguishes facts, hypotheses,
// recommendations, notes, and confirmed resolutions. Approval-controlled actions
// require explicit human approval before execution.

"use client";

import { useCallback, useEffect, useState } from "react";

import {
  ActionLog,
  ApiError,
  IncidentNote,
  InvestigationReport,
  RemediationPlan,
  ReportSection,
  apiFetch,
} from "../lib/api";
import { useAuth } from "../lib/auth";

function fmt(ts: string | null): string {
  if (!ts) return "—";
  try {
    return new Date(ts).toLocaleString();
  } catch {
    return ts;
  }
}

function confidencePct(c: number | null | undefined): string {
  return c == null ? "—" : `${Math.round(c * 100)}%`;
}

// --- Remediation Plans -------------------------------------------------------

export function RemediationPlans({ incidentId }: { incidentId: string }) {
  const { token } = useAuth();
  const [plans, setPlans] = useState<RemediationPlan[] | null>(null);

  useEffect(() => {
    if (!token) return;
    apiFetch<RemediationPlan[]>(`/api/actions/remediations/${incidentId}`, { token })
      .then(setPlans)
      .catch(() => setPlans(null));
  }, [token, incidentId]);

  if (!plans || plans.length === 0) return null;

  return (
    <section className="panel">
      <h2>
        Remediation recommendations ({plans.length}){" "}
        <span className="kind recommendation">AI recommendation</span>
      </h2>
      <p className="muted sm">
        Actionable remediation steps with risk assessment and verification.
        Production-changing actions are excluded. Confidence is indicative
        only.
      </p>
      {plans.map((p) => (
        <article key={p.id} className="task-card">
          <div className="task-head">
            <span className="pill sm">#{p.rank}</span>
            <strong>{p.title}</strong>
            <span className="muted sm">confidence {confidencePct(p.confidence)}</span>
          </div>
          <div className="muted sm" style={{ marginTop: 6 }}>
            {p.description}
          </div>
          {p.expected_benefit && (
            <div style={{ marginTop: 8 }}>
              <span className="kind fact">expected benefit</span>
              <div className="muted sm">{p.expected_benefit}</div>
            </div>
          )}
          {p.risk_assessment && (
            <div style={{ marginTop: 8 }}>
              <span className="kind note">risk</span>
              <div className="muted sm">{p.risk_assessment}</div>
            </div>
          )}
          {p.prerequisites && p.prerequisites.length > 0 && (
            <div style={{ marginTop: 8 }}>
              <span className="kind fact">prerequisites</span>
              <ul className="muted sm" style={{ margin: "4px 0 0 18px" }}>
                {p.prerequisites.map((s, i) => <li key={i}>{s}</li>)}
              </ul>
            </div>
          )}
          {p.verification_steps && p.verification_steps.length > 0 && (
            <div style={{ marginTop: 8 }}>
              <span className="kind fact">verification steps</span>
              <ul className="muted sm" style={{ margin: "4px 0 0 18px" }}>
                {p.verification_steps.map((s, i) => <li key={i}>{s}</li>)}
              </ul>
            </div>
          )}
          {p.rollback_considerations && (
            <div style={{ marginTop: 8 }}>
              <span className="kind note">rollback</span>
              <div className="muted sm">{p.rollback_considerations}</div>
            </div>
          )}
        </article>
      ))}
    </section>
  );
}

// --- Action Review / Approval Workflow ----------------------------------------

function decisionClass(d: string): string {
  switch (d) {
    case "approved": return "pill status-resolved";
    case "rejected": return "pill sev-critical";
    case "pending":  return "pill status-new";
    default:         return "pill";
  }
}

function outcomeClass(o: string): string {
  switch (o) {
    case "success": return "pill status-resolved";
    case "failed":  return "pill sev-critical";
    case "skipped": return "pill sev-medium";
    case "pending": return "pill status-new";
    default:        return "pill";
  }
}

export function ActionReview({ incidentId }: { incidentId: string }) {
  const { token } = useAuth();
  const [actions, setActions] = useState<ActionLog[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    if (!token) return;
    try {
      const data = await apiFetch<ActionLog[]>(
        `/api/actions?incident_id=${incidentId}`,
        { token },
      );
      setActions(data);
    } catch {
      setActions(null);
    }
  }, [token, incidentId]);

  useEffect(() => { reload(); }, [reload]);

  async function approve(id: string) {
    if (!token) return;
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`/api/actions/${id}/approve`, {
        method: "POST",
        token,
        body: {},
      });
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Approval failed.");
    } finally {
      setBusy(false);
    }
  }

  async function reject(id: string) {
    if (!token) return;
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`/api/actions/${id}/reject`, {
        method: "POST",
        token,
        body: {},
      });
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Rejection failed.");
    } finally {
      setBusy(false);
    }
  }

  if (!actions || actions.length === 0) return null;

  return (
    <section className="panel">
      <h2>Approval-controlled actions ({actions.length})</h2>
      <p className="muted sm">
        External actions require explicit human approval before execution.
        Approve or reject each proposed action below.
      </p>
      {error && <div className="alert">{error}</div>}
      {actions.map((a) => (
        <article key={a.id} className="task-card">
          <div className="task-head">
            <span className="pill sm">{a.action_type.replace(/_/g, " ")}</span>
            <span className={decisionClass(a.decision)}>{a.decision}</span>
            <span className={outcomeClass(a.execution_outcome)}>
              exec: {a.execution_outcome}
            </span>
          </div>
          {a.action_details && (
            <div className="muted sm" style={{ marginTop: 4 }}>
              {"title" in a.action_details && <div><strong>{String(a.action_details.title)}</strong></div>}
              {"repo_full_name" in a.action_details && (
                <div className="code-chip">{String(a.action_details.repo_full_name)}</div>
              )}
            </div>
          )}
          {a.external_url && (
            <div style={{ marginTop: 6 }}>
              <a href={a.external_url} target="_blank" rel="noreferrer" className="link sm">
                View external reference →
              </a>
            </div>
          )}
          {a.execution_error && (
            <div className="alert sm" style={{ marginTop: 6 }}>{a.execution_error}</div>
          )}
          {a.decided_at && (
            <div className="muted sm" style={{ marginTop: 4 }}>
              Decided: {fmt(a.decided_at)}
              {a.decision_rationale && ` — ${a.decision_rationale}`}
            </div>
          )}
          {a.decision === "pending" && (
            <div style={{ marginTop: 10, display: "flex", gap: 8 }}>
              <button
                className="btn primary sm"
                disabled={busy}
                onClick={() => approve(a.id)}
              >
                Approve
              </button>
              <button
                className="btn ghost sm"
                disabled={busy}
                onClick={() => reject(a.id)}
              >
                Reject
              </button>
            </div>
          )}
        </article>
      ))}
    </section>
  );
}

// --- Incident Notes & Corrections --------------------------------------------

const NOTE_KIND_LABELS: Record<string, string> = {
  note: "Note",
  correction: "Correction",
  resolution: "Resolution",
};

export function IncidentNotes({ incidentId }: { incidentId: string }) {
  const { token } = useAuth();
  const [notes, setNotes] = useState<IncidentNote[] | null>(null);
  const [kind, setKind] = useState("note");
  const [content, setContent] = useState("");
  const [isResolution, setIsResolution] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    if (!token) return;
    try {
      const data = await apiFetch<IncidentNote[]>(
        `/api/incidents/${incidentId}/notes`,
        { token },
      );
      setNotes(data);
    } catch {
      setNotes(null);
    }
  }, [token, incidentId]);

  useEffect(() => { reload(); }, [reload]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!token || !content.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`/api/incidents/${incidentId}/notes`, {
        method: "POST",
        token,
        body: { kind, content: content.trim(), is_resolution_evidence: isResolution },
      });
      setContent("");
      setIsResolution(false);
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to add note.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel">
      <h2>Notes &amp; corrections</h2>
      <p className="muted sm">
        Add notes, correct classifications, or record resolution evidence. User
        notes are visually distinguished from AI findings.
      </p>

      {notes && notes.length > 0 && (
        <div style={{ marginBottom: 16 }}>
          {notes.map((n) => (
            <article key={n.id} className="task-card">
              <div className="task-head">
                <span className={`kind ${n.kind === "correction" ? "note" : n.kind === "resolution" ? "resolution" : "fact"}`}>
                  {NOTE_KIND_LABELS[n.kind] ?? n.kind}
                </span>
                {n.is_resolution_evidence && (
                  <span className="pill status-resolved sm">resolution evidence</span>
                )}
                <span className="muted sm">{fmt(n.created_at)}</span>
              </div>
              <div className="muted sm" style={{ marginTop: 4, whiteSpace: "pre-wrap" }}>
                {n.content}
              </div>
            </article>
          ))}
        </div>
      )}

      <form onSubmit={submit} className="form" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        {error && <div className="alert">{error}</div>}
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <select value={kind} onChange={(e) => setKind(e.target.value)} style={{ width: "auto" }}>
            <option value="note">Note</option>
            <option value="correction">Correction</option>
            <option value="resolution">Resolution</option>
          </select>
          <label style={{ fontSize: 13, display: "flex", alignItems: "center", gap: 4 }}>
            <input
              type="checkbox"
              checked={isResolution}
              onChange={(e) => setIsResolution(e.target.checked)}
            />
            resolution evidence
          </label>
        </div>
        <textarea
          value={content}
          onChange={(e) => setContent(e.target.value)}
          placeholder="Add a note, correction, or resolution detail…"
          rows={3}
          style={{ width: "100%", resize: "vertical" }}
        />
        <button className="btn primary sm" disabled={busy || !content.trim()} type="submit">
          Add {NOTE_KIND_LABELS[kind] ?? "note"}
        </button>
      </form>
    </section>
  );
}

// --- Inline Feedback (submit directly from incident detail) -------------------

const FB_TYPES: { value: string; label: string; description: string }[] = [
  { value: "confirmed_root_cause", label: "Root Cause", description: "What actually caused this incident" },
  { value: "resolution_outcome", label: "Resolution", description: "What fixed it" },
  { value: "correction", label: "Correction", description: "What the AI got wrong" },
  { value: "general", label: "General", description: "Other feedback" },
];

const FB_STATUS_CLASS: Record<string, string> = {
  draft: "pill status-new",
  approved: "pill status-resolved",
  retired: "pill sev-medium",
};

type FeedbackRecord = {
  id: string;
  feedback_type: string;
  content: string;
  status: string;
  is_indexed: boolean;
  created_at: string;
  approved_at: string | null;
};

export function IncidentFeedback({ incidentId }: { incidentId: string }) {
  const { token } = useAuth();
  const [records, setRecords] = useState<FeedbackRecord[] | null>(null);
  const [fbType, setFbType] = useState("confirmed_root_cause");
  const [content, setContent] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    if (!token) return;
    try {
      const data = await apiFetch<FeedbackRecord[]>(
        `/api/feedback?incident_id=${incidentId}`,
        { token },
      );
      setRecords(data);
    } catch {
      setRecords(null);
    }
  }, [token, incidentId]);

  useEffect(() => { reload(); }, [reload]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!token || !content.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await apiFetch("/api/feedback", {
        method: "POST",
        token,
        body: {
          incident_id: incidentId,
          feedback_type: fbType,
          content: content.trim(),
        },
      });
      setContent("");
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to submit feedback.");
    } finally {
      setBusy(false);
    }
  }

  async function approve(id: string) {
    if (!token) return;
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`/api/feedback/${id}/approve`, {
        method: "POST",
        token,
        body: {},
      });
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to approve feedback.");
    } finally {
      setBusy(false);
    }
  }

  const selectedType = FB_TYPES.find((t) => t.value === fbType);

  return (
    <section className="panel">
      <h2>Feedback &amp; knowledge loop</h2>
      <p className="muted sm">
        Record what actually caused this incident and what fixed it. Approved
        feedback is indexed into the knowledge base for future investigations.
      </p>

      {records && records.length > 0 && (
        <div style={{ marginBottom: 16 }}>
          {records.map((r) => (
            <article key={r.id} className="task-card">
              <div className="task-head">
                <span className="kind fact">
                  {FB_TYPES.find((t) => t.value === r.feedback_type)?.label ?? r.feedback_type}
                </span>
                <span className={FB_STATUS_CLASS[r.status] ?? "pill"}>
                  {r.status}
                </span>
                {r.is_indexed && (
                  <span className="pill status-resolved sm">indexed</span>
                )}
                <span className="muted sm">{fmt(r.created_at)}</span>
              </div>
              <div className="muted sm" style={{ marginTop: 4, whiteSpace: "pre-wrap" }}>
                {r.content}
              </div>
              {r.status === "draft" && (
                <button
                  className="btn primary sm"
                  style={{ marginTop: 8 }}
                  disabled={busy}
                  onClick={() => approve(r.id)}
                >
                  Approve &amp; index
                </button>
              )}
            </article>
          ))}
        </div>
      )}

      <form onSubmit={submit} className="form" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        {error && <div className="alert">{error}</div>}
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <select value={fbType} onChange={(e) => setFbType(e.target.value)} style={{ width: "auto" }}>
            {FB_TYPES.map((t) => (
              <option key={t.value} value={t.value}>{t.label}</option>
            ))}
          </select>
          {selectedType && (
            <span className="muted sm">{selectedType.description}</span>
          )}
        </div>
        <textarea
          value={content}
          onChange={(e) => setContent(e.target.value)}
          placeholder="What actually caused or fixed this incident?"
          rows={3}
          style={{ width: "100%", resize: "vertical" }}
        />
        <button className="btn primary sm" disabled={busy || !content.trim()} type="submit">
          Submit feedback
        </button>
      </form>
    </section>
  );
}

// --- Investigation Report / Postmortem ----------------------------------------

function SectionKindTag({ kind }: { kind: string }) {
  return <span className={`kind ${kind}`}>{kind}</span>;
}

export function InvestigationReportPanel({ incidentId }: { incidentId: string }) {
  const { token } = useAuth();
  const [report, setReport] = useState<InvestigationReport | null>(null);

  useEffect(() => {
    if (!token) return;
    apiFetch<InvestigationReport | null>(`/api/incidents/${incidentId}/report`, { token })
      .then(setReport)
      .catch(() => setReport(null));
  }, [token, incidentId]);

  if (!report) return null;

  return (
    <section className="panel">
      <h2>
        {report.is_postmortem ? "Postmortem" : "Investigation Report"}{" "}
        <span className={`pill sev-${report.severity}`}>{report.severity}</span>
      </h2>

      <div className="task-card" style={{ marginTop: 8 }}>
        <div className="task-head">
          <strong>{report.report_title}</strong>
        </div>
        <p className="muted sm" style={{ marginTop: 6 }}>
          {report.executive_summary}
        </p>
      </div>

      {report.sections.map((s: ReportSection, i: number) => (
        <div key={i} className="task-card" style={{ marginTop: 8 }}>
          <div className="task-head">
            <SectionKindTag kind={s.kind} />
            <strong>{s.heading}</strong>
          </div>
          <div className="muted sm" style={{ marginTop: 6, whiteSpace: "pre-wrap" }}>
            {s.content}
          </div>
        </div>
      ))}

      <div className="task-card" style={{ marginTop: 8 }}>
        <div className="task-head">
          <SectionKindTag kind="fact" />
          <strong>Timeline</strong>
        </div>
        <div className="muted sm" style={{ marginTop: 4 }}>{report.timeline_summary}</div>
      </div>

      {report.uncertainty_explanation && (
        <div className="task-card" style={{ marginTop: 8 }}>
          <div className="task-head">
            <SectionKindTag kind="note" />
            <strong>Uncertainty &amp; limitations</strong>
          </div>
          <div className="muted sm" style={{ marginTop: 4 }}>
            {report.uncertainty_explanation}
          </div>
        </div>
      )}

      <div className="muted sm" style={{ marginTop: 12 }}>
        <strong>Summary:</strong> {report.hypothesis_count} hypothesis(es),{" "}
        {report.recommendation_count} recommendation(s),{" "}
        {report.related_incident_count} related incident(s).{" "}
        Affected: {report.affected_services.join(", ")}.{" "}
        {report.execution_summary}
      </div>
    </section>
  );
}
