"use client";

// Anomaly detection screen (SRS §10, FR-30, AC-18). Lists detected anomalies
// pending triage — an anomaly is NOT automatically an incident (§4.5). Users
// can dismiss, acknowledge, or promote anomalies to incidents.

import { useCallback, useEffect, useState } from "react";

import { AnomalyRecord, ApiError, apiFetch } from "../../lib/api";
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

function ScorePill({ score }: { score: number }) {
  const cls =
    score >= 75
      ? "pill sev-critical"
      : score >= 50
        ? "pill sev-high"
        : score >= 25
          ? "pill sev-medium"
          : "pill sev-low";
  return <span className={cls}>{score.toFixed(1)}</span>;
}

function StatusPill({ status }: { status: string }) {
  const cls =
    status === "detected"
      ? "pill sev-high"
      : status === "promoted"
        ? "pill sev-critical"
        : status === "acknowledged"
          ? "pill sev-medium"
          : "pill sev-low";
  return <span className={cls}>{status}</span>;
}

function AnomaliesContent() {
  const { token } = useAuth();
  const [anomalies, setAnomalies] = useState<AnomalyRecord[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [filterStatus, setFilterStatus] = useState("");
  const [detecting, setDetecting] = useState(false);

  const reload = useCallback(async () => {
    if (!token) return;
    try {
      const params = new URLSearchParams();
      if (filterStatus) params.set("status", filterStatus);
      const qs = params.toString() ? `?${params}` : "";
      const data = await apiFetch<AnomalyRecord[]>(`/api/anomalies${qs}`, { token });
      setAnomalies(data);
      setError(null);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to load anomalies.",
      );
    }
  }, [token, filterStatus]);

  useEffect(() => {
    reload();
  }, [reload]);

  async function handleDismiss(id: string) {
    if (!token) return;
    try {
      await apiFetch(`/api/anomalies/${id}/dismiss`, { method: "POST", token });
      await reload();
    } catch {}
  }

  async function handleAcknowledge(id: string) {
    if (!token) return;
    try {
      await apiFetch(`/api/anomalies/${id}/acknowledge`, { method: "POST", token });
      await reload();
    } catch {}
  }

  async function handleDetect() {
    if (!token || detecting) return;
    setDetecting(true);
    try {
      await apiFetch<AnomalyRecord[]>("/api/anomalies/detect", {
        method: "POST",
        token,
      });
      await reload();
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Detection failed.",
      );
    } finally {
      setDetecting(false);
    }
  }

  return (
    <div>
      {/* Controls */}
      <div className="panel" style={{ marginBottom: 16 }}>
        <div className="panel-head">
          <strong>Anomaly Detection</strong>
        </div>
        <div style={{ display: "flex", gap: 12, padding: "8px 16px 12px", alignItems: "center" }}>
          <select
            value={filterStatus}
            onChange={(e) => setFilterStatus(e.target.value)}
            style={{ padding: "4px 8px", borderRadius: 6, border: "1px solid var(--border)" }}
          >
            <option value="">All statuses</option>
            <option value="detected">Detected</option>
            <option value="promoted">Promoted</option>
            <option value="acknowledged">Acknowledged</option>
            <option value="dismissed">Dismissed</option>
          </select>
          <button className="pill sev-low" onClick={reload}>
            Refresh
          </button>
          <button
            className="pill sev-medium"
            onClick={handleDetect}
            disabled={detecting}
          >
            {detecting ? "Detecting…" : "Run Detection"}
          </button>
          <span className="muted" style={{ fontSize: 12 }}>
            Anomalies are alerts pending triage, not automatic incidents (§4.5)
          </span>
        </div>
      </div>

      {error && <p style={{ color: "var(--danger)" }}>{error}</p>}

      {/* Anomalies table */}
      <div className="panel">
        <div className="panel-head">
          <strong>Detected Anomalies</strong>
          <span className="muted" style={{ marginLeft: 8 }}>
            {anomalies.length} anomalies
          </span>
        </div>
        <table className="table">
          <thead>
            <tr>
              <th>Service</th>
              <th>Environment</th>
              <th>Category</th>
              <th>Score</th>
              <th>Observed</th>
              <th>Baseline</th>
              <th>Status</th>
              <th>Detected</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {anomalies.length === 0 && (
              <tr>
                <td colSpan={9} className="muted" style={{ textAlign: "center" }}>
                  No anomalies detected. Run detection or wait for sufficient event history.
                </td>
              </tr>
            )}
            {anomalies.map((a) => (
              <tr key={a.id}>
                <td style={{ fontWeight: 500 }}>{a.service_name}</td>
                <td>{a.environment ?? "—"}</td>
                <td>{a.category}</td>
                <td>
                  <ScorePill score={a.anomaly_score} />
                </td>
                <td>{a.observed_value.toFixed(1)}/hr</td>
                <td>
                  {a.baseline_mean.toFixed(1)}/hr
                  <span className="muted" style={{ fontSize: 11 }}>
                    {" "}(±{a.baseline_stddev.toFixed(1)})
                  </span>
                </td>
                <td>
                  <StatusPill status={a.status} />
                </td>
                <td>{fmt(a.detected_at)}</td>
                <td>
                  <div style={{ display: "flex", gap: 4 }}>
                    {a.status === "detected" && (
                      <>
                        <button
                          className="pill sm"
                          onClick={() => handleAcknowledge(a.id)}
                        >
                          Ack
                        </button>
                        <button
                          className="pill sm"
                          onClick={() => handleDismiss(a.id)}
                        >
                          Dismiss
                        </button>
                      </>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Description panel */}
      {anomalies.length > 0 && (
        <div className="panel" style={{ marginTop: 16 }}>
          <div className="panel-head">
            <strong>Details</strong>
          </div>
          <ul style={{ padding: "8px 16px 12px", margin: 0, listStyle: "none" }}>
            {anomalies
              .filter((a) => a.description)
              .slice(0, 5)
              .map((a) => (
                <li
                  key={a.id}
                  style={{
                    padding: "6px 0",
                    borderBottom: "1px solid var(--border)",
                    fontSize: 13,
                  }}
                >
                  <span style={{ fontWeight: 500 }}>{a.service_name}</span>
                  {" — "}
                  {a.description}
                </li>
              ))}
          </ul>
        </div>
      )}
    </div>
  );
}

export default function AnomaliesPage() {
  return (
    <AppShell>
      <AnomaliesContent />
    </AppShell>
  );
}
