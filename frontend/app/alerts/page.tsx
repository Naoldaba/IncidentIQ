"use client";

// Alert signals screen (SRS §10, FR-41, AC-22). Lists normalized alert/metric
// signals from external providers. Signals can be associated with services or
// incidents, or dismissed.

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { AlertSignal, ApiError, apiFetch } from "../../lib/api";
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

function SeverityPill({ severity }: { severity: string }) {
  const cls =
    severity === "critical"
      ? "pill sev-critical"
      : severity === "warning"
        ? "pill sev-high"
        : "pill sev-low";
  return <span className={cls}>{severity}</span>;
}

function StatusPill({ status }: { status: string }) {
  const cls =
    status === "associated"
      ? "pill sev-low"
      : status === "unsupported"
        ? "pill sev-high"
        : status === "dismissed"
          ? "pill sev-medium"
          : "pill sm";
  return <span className={cls}>{status}</span>;
}

function AlertsContent() {
  const { token } = useAuth();
  const [signals, setSignals] = useState<AlertSignal[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [filterStatus, setFilterStatus] = useState("");
  const [filterSource, setFilterSource] = useState("");

  const reload = useCallback(async () => {
    if (!token) return;
    try {
      const params = new URLSearchParams();
      if (filterStatus) params.set("status", filterStatus);
      if (filterSource) params.set("source", filterSource);
      const qs = params.toString() ? `?${params}` : "";
      const data = await apiFetch<AlertSignal[]>(`/api/alerts${qs}`, { token });
      setSignals(data);
      setError(null);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to load alert signals.",
      );
    }
  }, [token, filterStatus, filterSource]);

  useEffect(() => {
    reload();
  }, [reload]);

  async function handleDismiss(id: string) {
    if (!token) return;
    try {
      await apiFetch(`/api/alerts/${id}/dismiss`, { method: "POST", token });
      await reload();
    } catch {
      // shown as status change on next reload
    }
  }

  return (
    <div>
      {/* Filters */}
      <div className="panel" style={{ marginBottom: 16 }}>
        <div className="panel-head">
          <strong>Filters</strong>
        </div>
        <div style={{ display: "flex", gap: 12, padding: "8px 16px 12px" }}>
          <select
            value={filterStatus}
            onChange={(e) => setFilterStatus(e.target.value)}
            style={{ padding: "4px 8px", borderRadius: 6, border: "1px solid var(--border)" }}
          >
            <option value="">All statuses</option>
            <option value="new">New</option>
            <option value="associated">Associated</option>
            <option value="dismissed">Dismissed</option>
            <option value="unsupported">Unsupported</option>
          </select>
          <select
            value={filterSource}
            onChange={(e) => setFilterSource(e.target.value)}
            style={{ padding: "4px 8px", borderRadius: 6, border: "1px solid var(--border)" }}
          >
            <option value="">All sources</option>
            <option value="webhook">Webhook</option>
            <option value="manual">Manual</option>
            <option value="prometheus">Prometheus</option>
            <option value="datadog">Datadog</option>
            <option value="grafana">Grafana</option>
          </select>
          <button className="pill sev-low" onClick={reload}>
            Refresh
          </button>
        </div>
      </div>

      {error && <p style={{ color: "var(--danger)" }}>{error}</p>}

      {/* Alert signals table */}
      <div className="panel">
        <div className="panel-head">
          <strong>Alert signals</strong>
          <span className="muted" style={{ marginLeft: 8 }}>
            {signals.length} signals
          </span>
        </div>
        <table className="table">
          <thead>
            <tr>
              <th>Alert</th>
              <th>Severity</th>
              <th>Source</th>
              <th>Service</th>
              <th>Status</th>
              <th>Metric</th>
              <th>Occurred</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {signals.length === 0 && (
              <tr>
                <td colSpan={8} className="muted" style={{ textAlign: "center" }}>
                  No alert signals yet.
                </td>
              </tr>
            )}
            {signals.map((s) => (
              <tr key={s.id}>
                <td style={{ fontWeight: 500, maxWidth: 220, overflow: "hidden", textOverflow: "ellipsis" }}>
                  {s.alert_name}
                </td>
                <td>
                  <SeverityPill severity={s.severity} />
                </td>
                <td>{s.source}</td>
                <td>{s.service_name ?? "—"}</td>
                <td>
                  <StatusPill status={s.status} />
                </td>
                <td>
                  {s.metric_name ? (
                    <span>
                      {s.metric_name}: {s.metric_value ?? "—"}
                      {s.threshold != null && (
                        <span className="muted"> / {s.threshold}</span>
                      )}
                    </span>
                  ) : (
                    "—"
                  )}
                </td>
                <td>{fmt(s.occurred_at)}</td>
                <td>
                  {s.status === "new" && (
                    <button
                      className="pill sm"
                      onClick={() => handleDismiss(s.id)}
                    >
                      Dismiss
                    </button>
                  )}
                  {s.incident_id && (
                    <Link
                      href={`/incidents/${s.incident_id}`}
                      className="pill sm"
                      style={{ marginLeft: 4 }}
                    >
                      Incident
                    </Link>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default function AlertsPage() {
  return (
    <AppShell>
      <AlertsContent />
    </AppShell>
  );
}
