"use client";

// Knowledge Base screen (SRS §10, FR-21/22, §9.2). Lists knowledge records
// derived from resolved incidents, supports approval workflow, and provides
// semantic search over the approved knowledge base. Only approved records
// enter retrieval (FR-22, FR-44, AC-17).

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { ApiError, KnowledgeRecord, SimilarRecord, apiFetch } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { AppShell } from "../../components/AppShell";

function fmt(ts: string | null): string {
  if (!ts) return "—";
  try {
    return new Date(ts).toLocaleString();
  } catch {
    return ts;
  }
}

function StatusPill({ status }: { status: string }) {
  const cls =
    status === "approved"
      ? "pill sev-low"
      : status === "retired"
        ? "pill sev-medium"
        : "pill sm";
  return <span className={cls}>{status}</span>;
}

function KnowledgeContent() {
  const { token } = useAuth();
  const [records, setRecords] = useState<KnowledgeRecord[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [filterStatus, setFilterStatus] = useState<string>("");

  // Search state
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<SimilarRecord[] | null>(null);
  const [searching, setSearching] = useState(false);

  const reload = useCallback(async () => {
    if (!token) return;
    try {
      const qs = filterStatus ? `?record_status=${filterStatus}` : "";
      const data = await apiFetch<KnowledgeRecord[]>(`/api/knowledge${qs}`, {
        token,
      });
      setRecords(data);
      setError(null);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to load knowledge records.",
      );
    }
  }, [token, filterStatus]);

  useEffect(() => {
    reload();
  }, [reload]);

  async function approve(id: string) {
    if (!token) return;
    setBusy(true);
    try {
      await apiFetch(`/api/knowledge/${id}/approve`, { method: "POST", token });
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Approval failed.");
    } finally {
      setBusy(false);
    }
  }

  async function retire(id: string) {
    if (!token) return;
    setBusy(true);
    try {
      await apiFetch(`/api/knowledge/${id}/retire`, { method: "POST", token });
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Retirement failed.");
    } finally {
      setBusy(false);
    }
  }

  async function search(e: React.FormEvent) {
    e.preventDefault();
    if (!token || !query.trim()) return;
    setSearching(true);
    try {
      const data = await apiFetch<SimilarRecord[]>("/api/knowledge/search", {
        method: "POST",
        token,
        body: { query: query.trim(), limit: 10 },
      });
      setResults(data);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Search failed.");
    } finally {
      setSearching(false);
    }
  }

  return (
    <>
      {/* Semantic search (FR-21, AC-10) */}
      <section className="panel">
        <h2>Search Knowledge Base</h2>
        <p className="muted sm">
          Semantic search over approved knowledge records. Finds similar past
          incidents by content overlap — similarity is indicative, not calibrated.
        </p>
        <form onSubmit={search} className="form" style={{ display: "flex", gap: 8, marginTop: 12 }}>
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Describe the incident or error pattern…"
            style={{ flex: 1 }}
            aria-label="Search query"
          />
          <button type="submit" className="btn" disabled={searching || !query.trim()}>
            {searching ? "Searching…" : "Search"}
          </button>
        </form>

        {results && results.length === 0 && (
          <p className="muted" style={{ marginTop: 12 }}>
            No matching records found. Try a different query or check that approved
            records exist.
          </p>
        )}
        {results && results.length > 0 && (
          <div style={{ marginTop: 16 }}>
            <h3>
              Results ({results.length}){" "}
              <span className="kind fact">semantic match</span>
            </h3>
            {results.map((r) => (
              <article key={r.record.id} className="task-card">
                <div className="task-head">
                  <strong>{r.record.title}</strong>
                  <span className="muted sm">
                    similarity {Math.round(r.similarity * 100)}%
                  </span>
                </div>
                <div className="muted sm" style={{ marginTop: 4 }}>
                  <span className="pill sm">{r.record.service_name}</span>
                  <span className={`pill sev-${r.record.severity}`}>
                    {r.record.severity}
                  </span>
                  {r.record.incident_type && (
                    <span className="pill sm">{r.record.incident_type}</span>
                  )}
                </div>
                {r.record.root_cause && (
                  <div style={{ marginTop: 6 }}>
                    <span className="kind hypothesis">root cause</span>
                    <span className="muted sm"> {r.record.root_cause}</span>
                  </div>
                )}
                {r.record.resolution && (
                  <div style={{ marginTop: 4 }}>
                    <span className="kind recommendation">resolution</span>
                    <span className="muted sm"> {r.record.resolution}</span>
                  </div>
                )}
                <div className="muted sm" style={{ marginTop: 4 }}>
                  <Link
                    href={`/incidents/${r.record.source_incident_id}`}
                    className="link sm"
                  >
                    View source incident →
                  </Link>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>

      {/* Record listing with status filter */}
      <section className="panel">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <h2>Knowledge Records ({records.length})</h2>
          <label className="field" style={{ width: "auto", margin: 0 }}>
            <select
              value={filterStatus}
              onChange={(e) => setFilterStatus(e.target.value)}
              aria-label="Filter by status"
            >
              <option value="">All statuses</option>
              <option value="draft">Draft</option>
              <option value="approved">Approved</option>
              <option value="retired">Retired</option>
            </select>
          </label>
        </div>
        <p className="muted sm">
          Knowledge records are derived from resolved incidents. Only approved
          records enter semantic retrieval (FR-22).
        </p>

        {error && <div className="alert">{error}</div>}

        {records.length === 0 && (
          <p className="muted" style={{ marginTop: 12 }}>
            No knowledge records yet. Resolve an incident and create a record from
            its detail page.
          </p>
        )}

        {records.map((rec) => (
          <article key={rec.id} className="task-card">
            <div className="task-head">
              <strong>{rec.title}</strong>
              <StatusPill status={rec.status} />
            </div>
            <div className="muted sm" style={{ marginTop: 4 }}>
              <span className="pill sm">{rec.service_name}</span>
              <span className={`pill sev-${rec.severity}`}>{rec.severity}</span>
              {rec.incident_type && (
                <span className="pill sm">{rec.incident_type}</span>
              )}
              {rec.environment && <span className="muted"> · {rec.environment}</span>}
              {rec.has_embedding && <span className="muted"> · embedded</span>}
            </div>
            <div className="muted sm" style={{ marginTop: 4 }}>
              {rec.summary.length > 200
                ? rec.summary.slice(0, 200) + "…"
                : rec.summary}
            </div>
            {rec.root_cause && (
              <div style={{ marginTop: 4 }}>
                <span className="kind hypothesis">root cause</span>
                <span className="muted sm"> {rec.root_cause}</span>
              </div>
            )}
            {rec.resolution && (
              <div style={{ marginTop: 4 }}>
                <span className="kind recommendation">resolution</span>
                <span className="muted sm"> {rec.resolution}</span>
              </div>
            )}
            {rec.lessons_learned && (
              <div style={{ marginTop: 4 }}>
                <span className="kind note">lessons</span>
                <span className="muted sm"> {rec.lessons_learned}</span>
              </div>
            )}
            {rec.tags && rec.tags.length > 0 && (
              <div className="muted sm" style={{ marginTop: 4 }}>
                {rec.tags.map((t) => (
                  <span key={t} className="code-chip">
                    {t}
                  </span>
                ))}
              </div>
            )}
            <div
              className="muted sm"
              style={{ marginTop: 8, display: "flex", gap: 8, alignItems: "center" }}
            >
              <Link
                href={`/incidents/${rec.source_incident_id}`}
                className="link sm"
              >
                Source incident →
              </Link>
              <span>Created {fmt(rec.created_at)}</span>
              {rec.approved_at && <span>· Approved {fmt(rec.approved_at)}</span>}
            </div>
            <div style={{ marginTop: 8, display: "flex", gap: 8 }}>
              {rec.status === "draft" && (
                <button
                  className="btn sm"
                  disabled={busy}
                  onClick={() => approve(rec.id)}
                >
                  Approve
                </button>
              )}
              {rec.status !== "retired" && (
                <button
                  className="btn ghost sm"
                  disabled={busy}
                  onClick={() => retire(rec.id)}
                >
                  Retire
                </button>
              )}
            </div>
          </article>
        ))}
      </section>
    </>
  );
}

export default function KnowledgeBasePage() {
  return (
    <AppShell>
      <KnowledgeContent />
    </AppShell>
  );
}
