"use client";

// Knowledge Base screen. Two-column layout: a card list on the left with
// semantic search + status filter tabs, and a detail panel on the right
// showing the selected record's full content.

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { ApiError, KnowledgeRecord, SimilarRecord, apiFetch } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { AppShell } from "../../components/AppShell";
import { SearchIcon } from "../../components/icons";

function fmtDate(ts: string | null): string {
  if (!ts) return "—";
  try {
    return new Date(ts).toLocaleDateString("en-US", {
      month: "short",
      day: "numeric",
      year: "numeric",
    });
  } catch {
    return ts ?? "—";
  }
}

function resolvedLabel(rec: KnowledgeRecord): string {
  if (!rec.source_resolved_at) return "";
  const created = new Date(rec.created_at).getTime();
  const resolved = new Date(rec.source_resolved_at).getTime();
  if (Number.isNaN(created) || Number.isNaN(resolved)) return "";
  const diff = Math.abs(resolved - created);
  const mins = Math.round(diff / 60000);
  if (mins < 60) return `Resolved in ${mins}m`;
  const hrs = Math.round(mins / 60);
  return `Resolved in ${hrs}h`;
}

function recordType(rec: KnowledgeRecord): string {
  if (rec.incident_type) return rec.incident_type;
  if (rec.lessons_learned) return "Postmortem";
  if (rec.resolution) return "Resolution";
  return "Historical Incident";
}

const STATUS_TABS = [
  { value: "", label: "All" },
  { value: "approved", label: "Approved" },
  { value: "draft", label: "Drafts" },
  { value: "retired", label: "Retired" },
] as const;

function KnowledgeContent() {
  const { token } = useAuth();
  const [records, setRecords] = useState<KnowledgeRecord[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [filterStatus, setFilterStatus] = useState<string>("");
  const [filterSeverity, setFilterSeverity] = useState<string>("");
  const [selected, setSelected] = useState<KnowledgeRecord | null>(null);

  const [query, setQuery] = useState("");
  const [searchResults, setSearchResults] = useState<SimilarRecord[] | null>(null);
  const [searching, setSearching] = useState(false);

  const reload = useCallback(async () => {
    if (!token) return;
    try {
      const qs = filterStatus ? `?record_status=${filterStatus}` : "";
      const data = await apiFetch<KnowledgeRecord[]>(`/api/knowledge${qs}`, { token });
      setRecords(data);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load knowledge records.");
    }
  }, [token, filterStatus]);

  useEffect(() => {
    reload();
  }, [reload]);

  useEffect(() => {
    setSearchResults(null);
  }, [filterStatus]);

  async function approve(id: string) {
    if (!token) return;
    setBusy(true);
    try {
      await apiFetch(`/api/knowledge/${id}/approve`, { method: "POST", token });
      await reload();
      if (selected?.id === id) {
        setSelected((prev) => prev ? { ...prev, status: "approved" } : prev);
      }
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
      if (selected?.id === id) {
        setSelected((prev) => prev ? { ...prev, status: "retired" } : prev);
      }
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
        body: { query: query.trim(), limit: 20 },
      });
      setSearchResults(data);
      if (data.length > 0) setSelected(data[0].record);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Search failed.");
    } finally {
      setSearching(false);
    }
  }

  function clearSearch() {
    setQuery("");
    setSearchResults(null);
  }

  const isSearchMode = searchResults !== null;

  const displayRecords: { record: KnowledgeRecord; similarity?: number }[] = isSearchMode
    ? searchResults!.map((r) => ({ record: r.record, similarity: r.similarity }))
    : records
        .filter((r) => !filterSeverity || r.severity === filterSeverity)
        .map((r) => ({ record: r }));

  const statusCounts = {
    all: records.length,
    approved: records.filter((r) => r.status === "approved").length,
    draft: records.filter((r) => r.status === "draft").length,
    retired: records.filter((r) => r.status === "retired").length,
  };

  return (
    <>
      {/* Semantic search bar */}
      <section className="panel" style={{ marginTop: 0 }}>
        <h2 style={{ margin: "0 0 10px" }}>Semantic Search</h2>
        <form onSubmit={search} style={{ display: "flex", gap: 10 }}>
          <div style={{ flex: 1, position: "relative" }}>
            <span style={{ position: "absolute", left: 10, top: "50%", transform: "translateY(-50%)", color: "var(--muted)" }}>
              <SearchIcon size={16} />
            </span>
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Describe the incident or error pattern…"
              aria-label="Search query"
              style={{
                width: "100%",
                padding: "10px 12px 10px 34px",
                border: "1px solid var(--border-strong)",
                borderRadius: 8,
                fontSize: "0.9rem",
                background: "var(--panel)",
                color: "var(--text)",
                fontFamily: "inherit",
              }}
            />
          </div>
          <button type="submit" className="btn primary" disabled={searching || !query.trim()}>
            <SearchIcon size={14} />
            <span style={{ marginLeft: 6 }}>{searching ? "Searching…" : "Search Knowledge Base"}</span>
          </button>
          {isSearchMode && (
            <button type="button" className="btn" onClick={clearSearch}>
              Clear
            </button>
          )}
        </form>
      </section>

      {/* Filter tabs + severity */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: 12, flexWrap: "wrap", gap: 8 }}>
        <div style={{ display: "flex", gap: 4 }}>
          {STATUS_TABS.map((tab) => {
            const count = tab.value === "" ? statusCounts.all : statusCounts[tab.value as keyof typeof statusCounts] ?? 0;
            const active = filterStatus === tab.value;
            return (
              <button
                key={tab.value}
                className={active ? "btn primary sm" : "btn sm"}
                onClick={() => { setFilterStatus(tab.value); setSelected(null); }}
                style={{ borderRadius: 999 }}
              >
                {tab.label} ({count})
              </button>
            );
          })}
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <select
            value={filterSeverity}
            onChange={(e) => setFilterSeverity(e.target.value)}
            aria-label="Filter by severity"
            style={{ padding: "5px 10px", borderRadius: 8, border: "1px solid var(--border-strong)", fontSize: "0.82rem", background: "var(--panel)", color: "var(--text)", fontFamily: "inherit" }}
          >
            <option value="">All Severities</option>
            <option value="critical">Critical</option>
            <option value="high">High</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
          </select>
        </div>
      </div>

      {error && <div className="alert">{error}</div>}

      {isSearchMode && (
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: 10, fontSize: "0.82rem", color: "var(--muted)" }}>
          <span>Showing {displayRecords.length} semantic match{displayRecords.length !== 1 ? "es" : ""}</span>
          <span style={{ fontFamily: "ui-monospace, monospace", fontSize: "0.76rem" }}>Sorted by vector similarity</span>
        </div>
      )}

      {/* Two-column: card list + detail */}
      <div style={{ display: "grid", gridTemplateColumns: selected ? "1fr 1fr" : "1fr", gap: 12, marginTop: 10, alignItems: "start" }}>
        {/* Left: card list */}
        <div>
          {displayRecords.length === 0 && (
            <div className="panel">
              <p className="muted">
                {isSearchMode
                  ? "No matching records found. Try a different query."
                  : "No knowledge records yet. Resolve an incident and create a record from its detail page."}
              </p>
            </div>
          )}
          {displayRecords.map(({ record: rec, similarity }) => {
            const isSelected = selected?.id === rec.id;
            return (
              <article
                key={rec.id}
                onClick={() => setSelected(rec)}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") setSelected(rec); }}
                style={{
                  background: "var(--panel)",
                  border: isSelected ? "2px solid var(--accent)" : "1px solid var(--border)",
                  borderRadius: "var(--radius)",
                  padding: "14px 16px",
                  marginTop: 8,
                  cursor: "pointer",
                  boxShadow: isSelected ? "0 0 0 1px var(--accent)" : "var(--shadow)",
                }}
              >
                {/* Header: KB id, match %, severity, date */}
                <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <span style={{ fontFamily: "ui-monospace, monospace", fontSize: "0.8rem", fontWeight: 700, color: "var(--text-2)" }}>
                    KB-{rec.id.slice(0, 4).toUpperCase()}
                  </span>
                  {similarity != null && (
                    <span style={{ fontSize: "0.76rem", fontWeight: 700, color: "var(--accent)" }}>
                      {Math.round(similarity * 100)}% Match
                    </span>
                  )}
                  <span className={`pill sev-${rec.severity}`} style={{ fontSize: "0.7rem", padding: "1px 8px" }}>
                    {rec.severity.toUpperCase()}
                  </span>
                  <span style={{ marginLeft: "auto", fontSize: "0.78rem", color: "var(--muted)" }}>
                    {fmtDate(rec.created_at)}
                  </span>
                </div>

                {/* Title */}
                <div style={{ fontWeight: 700, fontSize: "0.95rem", marginTop: 6 }}>
                  {rec.title}
                </div>

                {/* Summary */}
                <div style={{ fontSize: "0.84rem", color: "var(--text-2)", marginTop: 4, lineHeight: 1.5 }}>
                  {rec.summary.length > 180 ? rec.summary.slice(0, 180) + "…" : rec.summary}
                </div>

                {/* Footer: services + type + resolved time */}
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: 8, gap: 8 }}>
                  <div>
                    <span className="code-chip">{rec.service_name}</span>
                  </div>
                  <div style={{ fontSize: "0.78rem", color: "var(--muted)", textAlign: "right" }}>
                    {recordType(rec)}
                    {resolvedLabel(rec) && <span> · {resolvedLabel(rec)}</span>}
                  </div>
                </div>
              </article>
            );
          })}
        </div>

        {/* Right: detail panel */}
        {selected && (
          <div className="panel" style={{ position: "sticky", top: 80, marginTop: 8 }}>
            {/* Header */}
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 8 }}>
              <div>
                <span style={{ fontFamily: "ui-monospace, monospace", fontSize: "0.8rem", fontWeight: 700, color: "var(--muted)" }}>
                  KB-{selected.id.slice(0, 4).toUpperCase()}
                </span>
                {selected.source_incident_id && (
                  <span style={{ fontSize: "0.78rem", color: "var(--muted)", marginLeft: 8 }}>
                    Source:{" "}
                    <Link href={`/incidents/${selected.source_incident_id}`} className="link sm">
                      INC-{selected.source_incident_id.slice(0, 4).toUpperCase()}
                    </Link>
                  </span>
                )}
              </div>
              <span
                className={
                  selected.status === "approved"
                    ? "pill ok"
                    : selected.status === "retired"
                      ? "pill off"
                      : "pill"
                }
                style={{ fontSize: "0.72rem", textTransform: "uppercase" }}
              >
                {selected.status}
              </span>
            </div>

            {/* Title */}
            <h3 style={{ margin: "10px 0 4px", fontSize: "1.05rem", fontWeight: 700 }}>
              {selected.title}
            </h3>

            {/* Meta */}
            <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginBottom: 12 }}>
              {selected.service_name} · {selected.severity}
              {selected.environment && <> · {selected.environment}</>}
              {selected.has_embedding && <> · Embedded</>}
            </div>

            {/* Summary */}
            <div style={{ fontSize: "0.88rem", lineHeight: 1.6, color: "var(--text-2)", marginBottom: 14 }}>
              {selected.summary}
            </div>

            {/* Root Cause */}
            {selected.root_cause && (
              <div style={{ marginBottom: 14 }}>
                <h4 style={{ margin: "0 0 4px", fontSize: "0.88rem", fontWeight: 700 }}>Root Cause</h4>
                <div style={{ fontSize: "0.86rem", lineHeight: 1.6, color: "var(--text-2)" }}>
                  {selected.root_cause}
                </div>
              </div>
            )}

            {/* Resolution */}
            {selected.resolution && (
              <div style={{ marginBottom: 14 }}>
                <h4 style={{ margin: "0 0 4px", fontSize: "0.88rem", fontWeight: 700 }}>Resolution</h4>
                <div style={{ fontSize: "0.86rem", lineHeight: 1.6, color: "var(--text-2)" }}>
                  {selected.resolution}
                </div>
              </div>
            )}

            {/* Lessons Learned */}
            {selected.lessons_learned && (
              <div style={{ marginBottom: 14 }}>
                <h4 style={{ margin: "0 0 4px", fontSize: "0.88rem", fontWeight: 700 }}>Lessons Learned</h4>
                <div style={{ fontSize: "0.86rem", lineHeight: 1.6, color: "var(--text-2)" }}>
                  {selected.lessons_learned}
                </div>
              </div>
            )}

            {/* Tags */}
            {selected.tags && selected.tags.length > 0 && (
              <div style={{ marginBottom: 14 }}>
                {selected.tags.map((t) => (
                  <span key={t} className="code-chip">{t}</span>
                ))}
              </div>
            )}

            {/* Dates */}
            <div style={{ fontSize: "0.78rem", color: "var(--muted)", borderTop: "1px solid var(--border)", paddingTop: 10, marginTop: 10 }}>
              <div>Created {fmtDate(selected.created_at)}</div>
              {selected.approved_at && <div>Approved {fmtDate(selected.approved_at)}</div>}
              {selected.source_resolved_at && <div>Source resolved {fmtDate(selected.source_resolved_at)}</div>}
            </div>

            {/* Actions */}
            <div style={{ display: "flex", gap: 8, marginTop: 12 }}>
              {selected.status === "draft" && (
                <button className="btn primary sm" disabled={busy} onClick={() => approve(selected.id)}>
                  Approve
                </button>
              )}
              {selected.status !== "retired" && (
                <button className="btn sm" disabled={busy} onClick={() => retire(selected.id)}>
                  Retire
                </button>
              )}
              <Link href={`/incidents/${selected.source_incident_id}`} className="btn sm" style={{ textDecoration: "none" }}>
                View Source Incident
              </Link>
            </div>
          </div>
        )}
      </div>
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
