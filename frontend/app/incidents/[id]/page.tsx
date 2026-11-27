"use client";

// Incident detail screen (SRS §10). Shows the incident, its events, affected
// service, status, and a derived timeline, plus authorized controls to advance
// the lifecycle (FR-08) and override severity (FR-15). The UI distinguishes
// observed facts (events, timeline) from controls; AI hypotheses and
// recommendations arrive with the investigation phases.

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import {
  ApiError,
  EventRecord,
  IncidentDetail,
  Investigation,
  InvestigationFindings,
  SEVERITIES,
  STATUS_TRANSITIONS,
  TimelineEntry,
  apiFetch,
} from "../../../lib/api";
import { useAuth } from "../../../lib/auth";
import { AppShell } from "../../../components/AppShell";
import {
  ChangeAnalysis,
  HistoricalMatches,
  Hypotheses,
  RelatedIncidents,
} from "../../../components/findings";
import {
  ActionReview,
  IncidentNotes,
  InvestigationReportPanel,
  RemediationPlans,
} from "../../../components/response";
import { RiskPanel } from "../../../components/RiskPanel";

function fmt(ts: string): string {
  try {
    return new Date(ts).toLocaleString();
  } catch {
    return ts;
  }
}

function DetailContent({ id }: { id: string }) {
  const { token } = useAuth();
  const router = useRouter();
  const [incident, setIncident] = useState<IncidentDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const reload = useCallback(async () => {
    if (!token) return;
    try {
      const data = await apiFetch<IncidentDetail>(`/api/incidents/${id}`, { token });
      setIncident(data);
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setError("Incident not found.");
      } else {
        setError(err instanceof ApiError ? err.message : "Failed to load incident.");
      }
    }
  }, [token, id]);

  useEffect(() => {
    reload();
  }, [reload]);

  async function changeStatus(status: string) {
    if (!token) return;
    setActionError(null);
    setBusy(true);
    try {
      await apiFetch(`/api/incidents/${id}/status`, {
        method: "PATCH",
        token,
        body: { status },
      });
      await reload();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Could not change status.");
    } finally {
      setBusy(false);
    }
  }

  async function changeSeverity(severity: string) {
    if (!token) return;
    setActionError(null);
    setBusy(true);
    try {
      await apiFetch(`/api/incidents/${id}/severity`, {
        method: "PATCH",
        token,
        body: { severity },
      });
      await reload();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Could not change severity.");
    } finally {
      setBusy(false);
    }
  }

  if (error) {
    return (
      <>
        <div className="page-head">
          <h1>Incident</h1>
        </div>
        <div className="alert">{error}</div>
        <Link href="/incidents" className="btn ghost">
          ← Back to incidents
        </Link>
      </>
    );
  }

  if (!incident) {
    return (
      <section className="panel">
        <p className="muted">Loading…</p>
      </section>
    );
  }

  const nextStatuses = STATUS_TRANSITIONS[incident.status] ?? [];

  return (
    <>
      <div className="page-head">
        <div>
          <Link href="/incidents" className="link sm">
            ← Incidents
          </Link>
          <h1>{incident.title}</h1>
          <p className="sub">
            <span className={`pill crit-${incident.severity}`}>
              {incident.severity}
            </span>{" "}
            <span className={`pill status-${incident.status.toLowerCase()}`}>
              {incident.status}
            </span>{" "}
            <span className="pill">{incident.service_name}</span>
            {incident.environment && (
              <span className="pill">{incident.environment}</span>
            )}
          </p>
        </div>
      </div>

      <section className="panel">
        <h2>Overview</h2>
        <div className="row">
          <span>Events</span>
          <span className="pill">{incident.event_count}</span>
        </div>
        <div className="row">
          <span>First seen</span>
          <span className="muted">{fmt(incident.first_seen_at)}</span>
        </div>
        <div className="row">
          <span>Last seen</span>
          <span className="muted">{fmt(incident.last_seen_at)}</span>
        </div>
        <div className="row">
          <span>Origin</span>
          <span className="muted">{incident.origin}</span>
        </div>
        {incident.fingerprint && (
          <div className="row">
            <span>Fingerprint</span>
            <span className="muted mono">{incident.fingerprint}</span>
          </div>
        )}
        {incident.description && (
          <p className="muted" style={{ marginTop: 10 }}>
            {incident.description}
          </p>
        )}
      </section>

      <section className="panel">
        <h2>Actions</h2>
        {actionError && <div className="alert">{actionError}</div>}
        <div className="form grid2">
          <label className="field">
            <span>Advance status (FR-08)</span>
            <select
              value=""
              disabled={busy || nextStatuses.length === 0}
              onChange={(e) => e.target.value && changeStatus(e.target.value)}
            >
              <option value="">
                {nextStatuses.length === 0 ? "no transitions" : "choose next status…"}
              </option>
              {nextStatuses.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Override severity (FR-15)</span>
            <select
              value={incident.severity}
              disabled={busy}
              onChange={(e) => changeSeverity(e.target.value)}
            >
              {SEVERITIES.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </label>
        </div>
      </section>

      <RiskPanel incidentId={incident.id} />
      <InvestigationList incidentId={incident.id} />
      <Findings incidentId={incident.id} />
      <RemediationPlans incidentId={incident.id} />
      <ActionReview incidentId={incident.id} />
      <InvestigationReportPanel incidentId={incident.id} />
      <IncidentNotes incidentId={incident.id} />
      <Timeline entries={incident.timeline} />
      <EventList events={incident.events} />
    </>
  );
}

// Investigation findings for the incident's latest run (§10): AI hypotheses,
// correlated incidents, and change analysis — each clearly labelled and framed as
// a signal, not proof. Empty until the worker finishes the investigation.
function Findings({ incidentId }: { incidentId: string }) {
  const { token } = useAuth();
  const [findings, setFindings] = useState<InvestigationFindings | null>(null);

  useEffect(() => {
    if (!token) return;
    apiFetch<InvestigationFindings>(`/api/incidents/${incidentId}/findings`, { token })
      .then(setFindings)
      .catch(() => setFindings(null));
  }, [token, incidentId]);

  if (!findings) return null;
  const empty =
    findings.hypotheses.length === 0 &&
    findings.related_incidents.length === 0 &&
    findings.change_references.length === 0 &&
    (findings.historical_matches ?? []).length === 0;
  if (empty) return null;

  return (
    <>
      <Hypotheses items={findings.hypotheses} />
      <RelatedIncidents items={findings.related_incidents} />
      <HistoricalMatches items={findings.historical_matches ?? []} />
      <ChangeAnalysis items={findings.change_references} />
    </>
  );
}

function statusPill(status: string): string {
  const s = status.toLowerCase().replace(/\s+/g, "-");
  return `pill inv-${s}`;
}

function InvestigationList({ incidentId }: { incidentId: string }) {
  const { token } = useAuth();
  const [runs, setRuns] = useState<Investigation[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!token) return;
    apiFetch<Investigation[]>(`/api/incidents/${incidentId}/investigations`, { token })
      .then(setRuns)
      .catch((err) =>
        setError(err instanceof ApiError ? err.message : "Failed to load investigations."),
      );
  }, [token, incidentId]);

  return (
    <section className="panel">
      <h2>Investigations</h2>
      <p className="muted sm">
        Each new incident is investigated by the orchestrator (AC-5). Open a run to
        see its agent trace, evidence, and audit trail.
      </p>
      {error && <div className="alert">{error}</div>}
      {runs && runs.length === 0 && (
        <p className="muted">
          No investigation yet — the worker creates one shortly after intake.
        </p>
      )}
      {runs &&
        runs.map((run) => (
          <Link
            key={run.id}
            href={`/investigations/${run.id}`}
            className="link"
            style={{ display: "block", marginTop: 8 }}
          >
            <div className="row">
              <span>
                <strong>Run #{run.run_number}</strong>{" "}
                <span className={statusPill(run.status)}>{run.status}</span>
              </span>
              <span className="muted sm">{fmt(run.created_at)}</span>
            </div>
            {run.final_summary && (
              <div className="muted sm">{run.final_summary}</div>
            )}
          </Link>
        ))}
    </section>
  );
}

function Timeline({ entries }: { entries: TimelineEntry[] }) {
  if (entries.length === 0) return null;
  return (
    <section className="panel">
      <h2>Timeline</h2>
      <ul className="timeline">
        {entries.map((entry, i) => (
          <li key={i} className="timeline-item">
            <div className="timeline-dot" aria-hidden />
            <div>
              <div className="timeline-head">
                <strong>{entry.title}</strong>
                {entry.source && <span className="pill sm">{entry.source}</span>}
              </div>
              <div className="muted sm">{fmt(entry.timestamp)}</div>
              {entry.detail && <div className="muted">{entry.detail}</div>}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

function EventList({ events }: { events: EventRecord[] }) {
  return (
    <section className="panel">
      <h2>Events ({events.length})</h2>
      {events.length === 0 && <p className="muted">No events recorded.</p>}
      {events.map((e) => (
        <article key={e.id} className="event-card">
          <div className="event-head">
            <strong>{e.title}</strong>
            <span className="pill sm">{e.event_type}</span>
            {e.level && <span className="pill sm">{e.level}</span>}
          </div>
          <div className="muted sm">
            {fmt(e.occurred_at)}
            {e.release && ` · ${e.release}`}
            {e.platform && ` · ${e.platform}`}
          </div>
          {e.error_type && (
            <div className="sm">
              <span className="muted">Error:</span> {e.error_type}
              {e.error_message && ` — ${e.error_message}`}
            </div>
          )}
          {e.trace_id && (
            <div className="sm muted mono">trace {e.trace_id}</div>
          )}
          {e.stack_trace && (
            <pre className="stack">{e.stack_trace}</pre>
          )}
        </article>
      ))}
    </section>
  );
}

export default function IncidentDetailPage() {
  const params = useParams();
  const id = Array.isArray(params.id) ? params.id[0] : (params.id as string);
  return (
    <AppShell>
      <DetailContent id={id} />
    </AppShell>
  );
}
