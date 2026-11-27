"use client";

// Reliability analytics screen (SRS §10, FR-31). Summarizes incident counts,
// severity distribution, recurrence, service distribution, event-rate anomalies,
// and historical resolution patterns.

import { useEffect, useState } from "react";

import { ReliabilityOverview, ApiError, apiFetch } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { AppShell } from "../../components/AppShell";

const SEV = {
  critical: { label: "Critical", color: "var(--sev-critical)" },
  high: { label: "High", color: "var(--sev-high)" },
  medium: { label: "Medium", color: "var(--sev-medium)" },
  low: { label: "Low", color: "var(--sev-low)" },
} as const;

type SevKey = keyof typeof SEV;
const SEV_ORDER: SevKey[] = ["critical", "high", "medium", "low"];

function AnalyticsContent() {
  const { token } = useAuth();
  const [data, setData] = useState<ReliabilityOverview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [days, setDays] = useState(30);

  useEffect(() => {
    if (!token) return;
    apiFetch<ReliabilityOverview>(`/api/analytics/overview?days=${days}`, { token })
      .then(setData)
      .catch((err) =>
        setError(err instanceof ApiError ? err.message : "Failed to load analytics."),
      );
  }, [token, days]);

  if (error) {
    return <p style={{ color: "var(--danger)" }}>{error}</p>;
  }

  if (!data) {
    return <p className="muted">Loading analytics…</p>;
  }

  const totalSev =
    data.severity_breakdown.critical +
    data.severity_breakdown.high +
    data.severity_breakdown.medium +
    data.severity_breakdown.low;

  return (
    <div>
      {/* Time range selector */}
      <div style={{ marginBottom: 16, display: "flex", gap: 8, alignItems: "center" }}>
        <span className="muted">Period:</span>
        {[7, 14, 30, 90].map((d) => (
          <button
            key={d}
            className={d === days ? "pill sev-low" : "pill sm"}
            onClick={() => setDays(d)}
          >
            {d}d
          </button>
        ))}
      </div>

      {/* KPI row */}
      <div className="kpi-grid">
        <div className="kpi">
          <div className="kpi-head">
            <span className="kpi-title">Total Incidents</span>
          </div>
          <div className="kpi-value">
            <span className="num">{data.total_incidents}</span>
          </div>
          <div className="kpi-caption">
            {data.open_incidents} open · {data.resolved_incidents} resolved
          </div>
        </div>
        <div className="kpi">
          <div className="kpi-head">
            <span className="kpi-title">Mean Time to Resolve</span>
          </div>
          <div className="kpi-value">
            <span className="num">
              {data.mttr_hours != null ? `${data.mttr_hours.toFixed(1)}h` : "—"}
            </span>
          </div>
          <div className="kpi-caption">
            Across {data.resolved_incidents} resolved incidents
          </div>
        </div>
        <div className="kpi">
          <div className="kpi-head">
            <span className="kpi-title">Active Anomalies</span>
          </div>
          <div className="kpi-value">
            <span className={data.active_anomaly_count > 0 ? "num" : "num pos"}>
              {data.active_anomaly_count}
            </span>
          </div>
          <div className="kpi-caption">Pending triage (FR-30)</div>
        </div>
        <div className="kpi">
          <div className="kpi-head">
            <span className="kpi-title">Services Affected</span>
          </div>
          <div className="kpi-value">
            <span className="num">{data.service_summaries.length}</span>
          </div>
          <div className="kpi-caption">With incidents in period</div>
        </div>
      </div>

      {/* Severity distribution */}
      <div className="dash-grid c-2-1">
        <section className="panel">
          <div className="panel-head">
            <div>
              <h2>Incident Trend</h2>
              <div className="panel-sub">Daily incidents by severity ({days} days)</div>
            </div>
            <div className="chart-legend">
              {SEV_ORDER.map((k) => (
                <span className="legend-item" key={k}>
                  <span className="legend-swatch" style={{ background: SEV[k].color }} />
                  {SEV[k].label}
                </span>
              ))}
            </div>
          </div>
          <TrendChart data={data.daily_trend} />
        </section>

        <section className="panel">
          <div className="panel-head">
            <div>
              <h2>Severity Distribution</h2>
              <div className="panel-sub">{totalSev} incidents in period</div>
            </div>
          </div>
          <div className="sev-bar">
            {SEV_ORDER.map((k) => {
              const count = data.severity_breakdown[k];
              return count > 0 ? (
                <span
                  key={k}
                  style={{
                    width: `${(count / (totalSev || 1)) * 100}%`,
                    background: SEV[k].color,
                  }}
                />
              ) : null;
            })}
          </div>
          <ul className="sev-list">
            {SEV_ORDER.map((k) => {
              const count = data.severity_breakdown[k];
              const pct = totalSev ? ((count / totalSev) * 100).toFixed(1) : "0.0";
              return (
                <li key={k}>
                  <span className="legend-swatch" style={{ background: SEV[k].color }} />
                  <span className="sev-name">{SEV[k].label}</span>
                  <span className="sev-count">{count}</span>
                  <span className="sev-pct">{pct}%</span>
                </li>
              );
            })}
          </ul>
        </section>
      </div>

      {/* Service breakdown */}
      <section className="panel">
        <div className="panel-head">
          <div>
            <h2>Service Incident Distribution</h2>
            <div className="panel-sub">
              Incidents per service with recurrence count
            </div>
          </div>
        </div>
        <table className="table">
          <thead>
            <tr>
              <th>Service</th>
              <th>Total</th>
              <th>Open</th>
              <th>Critical</th>
              <th>High</th>
              <th>Medium</th>
              <th>Low</th>
              <th>Recurrence</th>
            </tr>
          </thead>
          <tbody>
            {data.service_summaries.length === 0 && (
              <tr>
                <td colSpan={8} className="muted" style={{ textAlign: "center" }}>
                  No service data for this period.
                </td>
              </tr>
            )}
            {data.service_summaries.map((s) => (
              <tr key={s.service_name}>
                <td style={{ fontWeight: 500 }}>{s.service_name}</td>
                <td>{s.total_incidents}</td>
                <td>{s.open_incidents}</td>
                <td>
                  {s.severity_breakdown.critical > 0 ? (
                    <span className="pill sev-critical">{s.severity_breakdown.critical}</span>
                  ) : (
                    "0"
                  )}
                </td>
                <td>
                  {s.severity_breakdown.high > 0 ? (
                    <span className="pill sev-high">{s.severity_breakdown.high}</span>
                  ) : (
                    "0"
                  )}
                </td>
                <td>{s.severity_breakdown.medium}</td>
                <td>{s.severity_breakdown.low}</td>
                <td>
                  {s.recurrence_count > 0 ? (
                    <span className="pill sev-medium">{s.recurrence_count}x</span>
                  ) : (
                    "—"
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}

function TrendChart({ data }: { data: ReliabilityOverview["daily_trend"] }) {
  if (!data || data.length === 0) {
    return <p className="muted" style={{ padding: 16 }}>No trend data.</p>;
  }

  const W = 700;
  const H = 200;
  const padTop = 12;
  const baseline = H - 24;
  const usableH = baseline - padTop;
  const slot = W / data.length;
  const barW = Math.min(30, slot * 0.62);

  const max = Math.max(1, ...data.map((d) => d.total));

  return (
    <>
      <svg
        className="chart"
        viewBox={`0 0 ${W} ${H}`}
        preserveAspectRatio="none"
        role="img"
        aria-label="Stacked bar chart of daily incident counts by severity"
      >
        {data.map((day, i) => {
          const x = i * slot + (slot - barW) / 2;
          let y = baseline;
          return (
            <g key={i}>
              {SEV_ORDER.map((k) => {
                const count = day[k];
                const h = (count / max) * usableH;
                if (h <= 0) return null;
                y -= h;
                return (
                  <rect
                    key={k}
                    x={x}
                    y={y}
                    width={barW}
                    height={h}
                    rx={2}
                    fill={SEV[k].color}
                  />
                );
              })}
            </g>
          );
        })}
      </svg>
      <div className="chart-xaxis">
        {data.length > 2 && (
          <>
            <span>{data[0].date}</span>
            <span>{data[Math.floor(data.length / 2)].date}</span>
            <span>{data[data.length - 1].date}</span>
          </>
        )}
      </div>
    </>
  );
}

export default function AnalyticsPage() {
  return (
    <AppShell>
      <AnalyticsContent />
    </AppShell>
  );
}
