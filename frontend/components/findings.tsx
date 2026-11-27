// Shared Phase 4 investigation-finding panels (SRS §10, FR-16/20/23/24).
//
// Used by both the Investigation Trace and the Incident Detail screens so related
// incidents, ranked hypotheses, and change analysis read as one system. The UI
// visually distinguishes observed FACTS from AI HYPOTHESES and keeps the "not
// proof" framing the SRS requires for correlation and change impact (§13.3, §6.6).

import Link from "next/link";

import { ChangeReference, HistoricalMatch, Hypothesis, RelatedIncident } from "../lib/api";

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

function EvidenceBullets({
  label,
  kind,
  items,
}: {
  label: string;
  kind: string;
  items: string[] | null;
}) {
  if (!items || items.length === 0) return null;
  return (
    <div style={{ marginTop: 8 }}>
      <span className={`kind ${kind}`}>{label}</span>
      <ul className="muted sm" style={{ margin: "6px 0 0 18px" }}>
        {items.map((it, i) => (
          <li key={i}>{it}</li>
        ))}
      </ul>
    </div>
  );
}

// Ranked competing root-cause hypotheses (FR-23/24) — candidates, never confirmed.
export function Hypotheses({ items }: { items: Hypothesis[] }) {
  if (!items || items.length === 0) return null;
  return (
    <section className="panel">
      <h2>
        Root-cause hypotheses ({items.length}){" "}
        <span className="kind hypothesis">AI hypothesis</span>
      </h2>
      <p className="muted sm">
        Ranked competing explanations with supporting and contradicting evidence and
        open questions. Candidates, not confirmed causes — confidence is indicative
        only (§6.6).
      </p>
      {items.map((h) => (
        <article key={h.id} className="task-card">
          <div className="task-head">
            <span className="pill sm">#{h.rank}</span>
            <strong>{h.statement}</strong>
            <span className="muted sm">confidence {confidencePct(h.confidence)}</span>
          </div>
          {h.rationale && (
            <div className="muted sm" style={{ marginTop: 6 }}>
              {h.rationale}
            </div>
          )}
          <EvidenceBullets label="supporting" kind="fact" items={h.supporting_evidence} />
          <EvidenceBullets
            label="contradicting"
            kind="note"
            items={h.contradicting_evidence}
          />
          <EvidenceBullets label="missing" kind="note" items={h.missing_information} />
        </article>
      ))}
    </section>
  );
}

// Related/duplicate/cascading incidents found by correlation (FR-16).
export function RelatedIncidents({ items }: { items: RelatedIncident[] }) {
  if (!items || items.length === 0) return null;
  return (
    <section className="panel">
      <h2>
        Related incidents ({items.length}) <span className="kind fact">observed</span>
      </h2>
      <p className="muted sm">
        Correlated by shared fingerprints, trace ids, and dependency relationships.
        Correlation is a signal, not proof of a shared cause.
      </p>
      {items.map((r) => (
        <div key={r.id} className="row">
          <span>
            <span className="pill sm">{r.relation_type}</span>{" "}
            <Link href={`/incidents/${r.related_incident_id}`} className="link">
              {r.related_incident_title ?? r.related_incident_id}
            </Link>
            {r.related_incident_service && (
              <span className="muted sm"> · {r.related_incident_service}</span>
            )}
          </span>
          <span className="muted sm">
            {(r.signals ?? []).join(", ")} · {confidencePct(r.confidence)}
          </span>
        </div>
      ))}
    </section>
  );
}

// Similar historical incidents from the knowledge base (FR-21, AC-10).
export function HistoricalMatches({ items }: { items: HistoricalMatch[] }) {
  if (!items || items.length === 0) return null;
  return (
    <section className="panel">
      <h2>
        Historical matches ({items.length}){" "}
        <span className="kind fact">knowledge base</span>
      </h2>
      <p className="muted sm">
        Similar past incidents from approved knowledge records. Source references and
        resolution summaries help inform the current investigation.
      </p>
      {items.map((m) => (
        <article key={m.record_id} className="task-card">
          <div className="task-head">
            <strong>{m.title}</strong>
            <span className="muted sm">
              similarity {confidencePct(m.similarity)}
            </span>
          </div>
          <div className="muted sm" style={{ marginTop: 4 }}>
            <span className="pill sm">{m.service_name}</span>
            <span className={`pill sev-${m.severity}`}>{m.severity}</span>
            {m.incident_type && <span className="pill sm">{m.incident_type}</span>}
            {m.environment && <span className="muted"> · {m.environment}</span>}
          </div>
          {m.root_cause && (
            <div style={{ marginTop: 8 }}>
              <span className="kind hypothesis">root cause</span>
              <div className="muted sm">{m.root_cause}</div>
            </div>
          )}
          {m.resolution && (
            <div style={{ marginTop: 8 }}>
              <span className="kind recommendation">resolution</span>
              <div className="muted sm">{m.resolution}</div>
            </div>
          )}
          {m.summary && (
            <div className="muted sm" style={{ marginTop: 6, fontSize: 12 }}>
              {m.summary.length > 300 ? m.summary.slice(0, 300) + "…" : m.summary}
            </div>
          )}
          <div className="muted sm" style={{ marginTop: 4 }}>
            <Link href={`/incidents/${m.source_incident_id}`} className="link sm">
              View source incident →
            </Link>
          </div>
        </article>
      ))}
    </section>
  );
}

// Code changes linked to the incident (FR-19/20) — a signal, explicitly not proof.
export function ChangeAnalysis({ items }: { items: ChangeReference[] }) {
  if (!items || items.length === 0) return null;
  return (
    <section className="panel">
      <h2>
        Change analysis ({items.length}){" "}
        <span className="kind hypothesis">possible impact</span>
      </h2>
      <p className="muted sm">
        Recent commits/PRs near the incident window. Temporal/technical proximity is a
        signal only — <strong>not proof of causation</strong>.
      </p>
      {items.map((c) => (
        <article key={c.id} className="task-card">
          <div className="task-head">
            <span className="pill sm">{c.change_type}</span>
            {c.url ? (
              <a href={c.url} target="_blank" rel="noreferrer" className="link">
                <strong>{c.title ?? c.external_id}</strong>
              </a>
            ) : (
              <strong>{c.title ?? c.external_id}</strong>
            )}
            <span className="muted sm">confidence {confidencePct(c.confidence)}</span>
          </div>
          <div className="muted sm" style={{ marginTop: 4 }}>
            <span className="code-chip">{c.repo_full_name}</span>
            {c.author && ` · ${c.author}`}
            {c.changed_at && ` · ${fmt(c.changed_at)}`}
          </div>
          {c.correlation_rationale && (
            <div className="muted sm" style={{ marginTop: 6 }}>
              {c.correlation_rationale}
            </div>
          )}
          {c.changed_files && c.changed_files.length > 0 && (
            <div className="muted sm" style={{ marginTop: 6 }}>
              files:{" "}
              {c.changed_files
                .map((f) => f.filename)
                .filter(Boolean)
                .join(", ")}
            </div>
          )}
        </article>
      ))}
    </section>
  );
}
