"use client";

// Feedback & resolution review screen (SRS §10, FR-44, §9.2, AC-21).
// Lists feedback records, supports approval workflow (only approved records
// enter retrieval), and allows corrections and retirement.

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import {
  ApiError,
  FeedbackRecord,
  FEEDBACK_TYPES,
  apiFetch,
} from "../../lib/api";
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

function TypePill({ type }: { type: string }) {
  const labels: Record<string, string> = {
    correction: "Correction",
    confirmed_root_cause: "Root cause",
    resolution_outcome: "Resolution",
    general: "General",
  };
  return <span className="pill sm">{labels[type] ?? type}</span>;
}

function FeedbackContent() {
  const { token } = useAuth();
  const [records, setRecords] = useState<FeedbackRecord[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [filterStatus, setFilterStatus] = useState("");
  const [busy, setBusy] = useState<string | null>(null);

  // Create form
  const [showForm, setShowForm] = useState(false);
  const [incidentId, setIncidentId] = useState("");
  const [fbType, setFbType] = useState("general");
  const [content, setContent] = useState("");
  const [createError, setCreateError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    if (!token) return;
    try {
      const qs = filterStatus ? `?status=${filterStatus}` : "";
      const data = await apiFetch<FeedbackRecord[]>(`/api/feedback${qs}`, {
        token,
      });
      setRecords(data);
      setError(null);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to load feedback records.",
      );
    }
  }, [token, filterStatus]);

  useEffect(() => {
    reload();
  }, [reload]);

  async function handleApprove(id: string) {
    if (!token) return;
    setBusy(id);
    try {
      await apiFetch(`/api/feedback/${id}/approve`, { method: "POST", token });
      await reload();
    } catch {
      // status change visible on reload
    } finally {
      setBusy(null);
    }
  }

  async function handleRetire(id: string) {
    if (!token) return;
    setBusy(id);
    try {
      await apiFetch(`/api/feedback/${id}/retire`, { method: "POST", token });
      await reload();
    } catch {
      // visible on reload
    } finally {
      setBusy(null);
    }
  }

  async function handleCreate() {
    if (!token || !incidentId.trim() || !content.trim()) return;
    setCreateError(null);
    try {
      await apiFetch("/api/feedback", {
        method: "POST",
        token,
        body: {
          incident_id: incidentId.trim(),
          feedback_type: fbType,
          content: content.trim(),
        },
      });
      setShowForm(false);
      setIncidentId("");
      setContent("");
      setFbType("general");
      await reload();
    } catch (err) {
      setCreateError(
        err instanceof ApiError ? err.message : "Failed to create feedback.",
      );
    }
  }

  return (
    <div>
      {/* Controls */}
      <div className="panel" style={{ marginBottom: 16 }}>
        <div className="panel-head">
          <strong>Filters</strong>
          <button
            className="pill sev-low"
            style={{ marginLeft: "auto" }}
            onClick={() => setShowForm(!showForm)}
          >
            {showForm ? "Cancel" : "+ New feedback"}
          </button>
        </div>
        <div style={{ display: "flex", gap: 12, padding: "8px 16px 12px" }}>
          <select
            value={filterStatus}
            onChange={(e) => setFilterStatus(e.target.value)}
            style={{ padding: "4px 8px", borderRadius: 6, border: "1px solid var(--border)" }}
          >
            <option value="">All statuses</option>
            <option value="draft">Draft</option>
            <option value="approved">Approved</option>
            <option value="retired">Retired</option>
          </select>
          <button className="pill sm" onClick={reload}>
            Refresh
          </button>
        </div>
      </div>

      {/* Create form */}
      {showForm && (
        <div className="panel" style={{ marginBottom: 16 }}>
          <div className="panel-head">
            <strong>Add feedback</strong>
          </div>
          <div style={{ padding: "12px 16px", display: "flex", flexDirection: "column", gap: 10 }}>
            <input
              placeholder="Incident ID (UUID)"
              value={incidentId}
              onChange={(e) => setIncidentId(e.target.value)}
              style={{ padding: "6px 10px", borderRadius: 6, border: "1px solid var(--border)", width: "100%" }}
            />
            <select
              value={fbType}
              onChange={(e) => setFbType(e.target.value)}
              style={{ padding: "6px 10px", borderRadius: 6, border: "1px solid var(--border)" }}
            >
              {FEEDBACK_TYPES.map((t) => (
                <option key={t} value={t}>
                  {t.replace(/_/g, " ")}
                </option>
              ))}
            </select>
            <textarea
              placeholder="Feedback content…"
              value={content}
              onChange={(e) => setContent(e.target.value)}
              rows={4}
              style={{ padding: "6px 10px", borderRadius: 6, border: "1px solid var(--border)", width: "100%", resize: "vertical" }}
            />
            {createError && (
              <p style={{ color: "var(--danger)", margin: 0 }}>{createError}</p>
            )}
            <button className="pill sev-low" onClick={handleCreate}>
              Submit feedback
            </button>
          </div>
        </div>
      )}

      {error && <p style={{ color: "var(--danger)" }}>{error}</p>}

      {/* Feedback records list */}
      <div className="panel">
        <div className="panel-head">
          <strong>Feedback records</strong>
          <span className="muted" style={{ marginLeft: 8 }}>
            {records.length} records
          </span>
        </div>
        <table className="table">
          <thead>
            <tr>
              <th>Type</th>
              <th>Content</th>
              <th>Status</th>
              <th>Indexed</th>
              <th>Created</th>
              <th>Approved</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {records.length === 0 && (
              <tr>
                <td colSpan={7} className="muted" style={{ textAlign: "center" }}>
                  No feedback records yet.
                </td>
              </tr>
            )}
            {records.map((r) => (
              <tr key={r.id}>
                <td>
                  <TypePill type={r.feedback_type} />
                </td>
                <td
                  style={{
                    maxWidth: 300,
                    overflow: "hidden",
                    textOverflow: "ellipsis",
                    whiteSpace: "nowrap",
                  }}
                  title={r.content}
                >
                  {r.content}
                </td>
                <td>
                  <StatusPill status={r.status} />
                </td>
                <td>
                  {r.is_indexed ? (
                    <span style={{ color: "var(--ok)" }}>Yes</span>
                  ) : (
                    <span className="muted">No</span>
                  )}
                </td>
                <td>{fmt(r.created_at)}</td>
                <td>{fmt(r.approved_at)}</td>
                <td style={{ display: "flex", gap: 4 }}>
                  {r.status === "draft" && (
                    <button
                      className="pill sev-low"
                      onClick={() => handleApprove(r.id)}
                      disabled={busy === r.id}
                    >
                      Approve
                    </button>
                  )}
                  {r.status === "approved" && (
                    <button
                      className="pill sev-medium"
                      onClick={() => handleRetire(r.id)}
                      disabled={busy === r.id}
                    >
                      Retire
                    </button>
                  )}
                  <Link
                    href={`/incidents/${r.incident_id}`}
                    className="pill sm"
                  >
                    Incident
                  </Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default function FeedbackPage() {
  return (
    <AppShell>
      <FeedbackContent />
    </AppShell>
  );
}
