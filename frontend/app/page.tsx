"use client";

// Operations Overview dashboard. All data comes from the API — KPIs from
// /api/analytics/overview, incidents from /api/incidents, and audit events
// from /api/audit. Empty states render when no data exists.

import Link from "next/link";
import { ReactElement, useEffect, useMemo, useState } from "react";

import {
  AuditEvent,
  Incident,
  ReliabilityOverview,
  ServiceIncidentSummary,
  apiFetch,
} from "../lib/api";
import { useAuth } from "../lib/auth";
import { AppShell } from "../components/AppShell";
import {
  AlertCircleIcon,
  CheckCircleIcon,
  CpuIcon,
  DocIcon,
  FileIcon,
  SparkIcon,
  TargetIcon,
  UserCheckIcon,
} from "../components/icons";

const SEV = {
  critical: { label: "Critical", color: "var(--sev-critical)", priority: "P1" },
  high: { label: "High", color: "var(--sev-high)", priority: "P2" },
  medium: { label: "Medium", color: "var(--sev-medium)", priority: "P3" },
  low: { label: "Low", color: "var(--sev-low)", priority: "P4" },
} as const;

type SevKey = keyof typeof SEV;
const SEV_ORDER: SevKey[] = ["critical", "high", "medium", "low"];

type ActiveRow = {
  id: string;
  incidentId: string;
  title: string;
  severity: SevKey;
  services: string[];
  progress: string;
  progressKind: "running" | "ready" | "triaged" | "monitoring";
  updated: string;
};

function sevKey(s: string): SevKey {
  const k = s.toLowerCase();
  return (SEV_ORDER as string[]).includes(k) ? (k as SevKey) : "low";
}

function relativeTime(iso: string): string {
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "";
  const diff = Math.max(0, Date.now() - then);
  const m = Math.floor(diff / 60000);
  if (m < 1) return "just now";
  if (m < 60) return `${m}m ago`;
  const h = Math.floor(m / 60);
  const rem = m % 60;
  if (h < 24) return rem ? `${h}h ${rem}m ago` : `${h}h ago`;
  const d = Math.floor(h / 24);
  return `${d}d ago`;
}

function progressKindFor(status: string): ActiveRow["progressKind"] {
  switch (status) {
    case "Investigating":
      return "running";
    case "Open":
    case "Mitigating":
      return "ready";
    case "Resolved":
    case "Closed":
      return "monitoring";
    default:
      return "triaged";
  }
}

function toActiveRows(incidents: Incident[]): ActiveRow[] {
  const open = incidents.filter(
    (i) => i.status !== "Resolved" && i.status !== "Closed",
  );
  const rank: Record<string, number> = { critical: 0, high: 1, medium: 2, low: 3 };
  open.sort((a, b) => {
    const r = (rank[a.severity] ?? 9) - (rank[b.severity] ?? 9);
    if (r !== 0) return r;
    return new Date(b.last_seen_at).getTime() - new Date(a.last_seen_at).getTime();
  });
  return open.slice(0, 6).map((i) => ({
    id: i.id.slice(0, 8).toUpperCase(),
    incidentId: i.id,
    title: i.title,
    severity: sevKey(i.severity),
    services: i.service_name ? [i.service_name] : [],
    progress: i.status,
    progressKind: progressKindFor(i.status),
    updated: relativeTime(i.last_seen_at),
  }));
}

function severityCounts(incidents: Incident[]): Record<SevKey, number> {
  const open = incidents.filter(
    (i) => i.status !== "Resolved" && i.status !== "Closed",
  );
  const counts: Record<SevKey, number> = { critical: 0, high: 0, medium: 0, low: 0 };
  for (const i of open) counts[sevKey(i.severity)] += 1;
  return counts;
}

type Health = "healthy" | "at-risk" | "degraded";

function serviceHealth(svc: ServiceIncidentSummary): Health {
  if (svc.severity_breakdown.critical > 0) return "degraded";
  if (svc.severity_breakdown.high > 0 || svc.open_incidents > 2) return "at-risk";
  return "healthy";
}

function serviceMetrics(svc: ServiceIncidentSummary): string {
  const parts: string[] = [];
  parts.push(`${svc.total_incidents} incidents`);
  parts.push(`${svc.open_incidents} open`);
  if (svc.recurrence_count > 0) parts.push(`${svc.recurrence_count}x recurrence`);
  return parts.join(" · ");
}

function actorIcon(evt: AuditEvent): "agent" | "log" | "user" | "report" {
  if (evt.actor_kind === "agent" || evt.actor_kind === "orchestrator") return "agent";
  if (evt.actor_kind === "user") return "user";
  if (evt.operation.includes("report")) return "report";
  return "log";
}

function DashboardContent() {
  const { token } = useAuth();
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [analytics, setAnalytics] = useState<ReliabilityOverview | null>(null);
  const [auditEvents, setAuditEvents] = useState<AuditEvent[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!token) return;
    Promise.all([
      apiFetch<Incident[]>("/api/incidents", { token }).catch(() => []),
      apiFetch<ReliabilityOverview>("/api/analytics/overview?days=14", { token }).catch(
        () => null,
      ),
      apiFetch<AuditEvent[]>("/api/audit?limit=10", { token }).catch(() => []),
    ]).then(([inc, ana, aud]) => {
      setIncidents(inc);
      setAnalytics(ana);
      setAuditEvents(aud ?? []);
      setLoading(false);
    });
  }, [token]);

  const activeRows = useMemo(() => toActiveRows(incidents), [incidents]);

  const sevCounts = useMemo(() => severityCounts(incidents), [incidents]);

  const trend = analytics?.daily_trend ?? [];

  const activeTotal = SEV_ORDER.reduce((s, k) => s + sevCounts[k], 0);
  const critHigh = sevCounts.critical + " Critical · " + sevCounts.high + " High · ";
  const medLow = sevCounts.medium + sevCounts.low + " Med/Low";

  const svcSummaries = analytics?.service_summaries ?? [];

  if (loading) {
    return <p className="muted">Loading dashboard…</p>;
  }

  return (
    <>
      {/* KPI row */}
      <div className="kpi-grid">
        <Kpi
          title="Active Incidents"
          icon={<AlertCircleIcon />}
          value={String(activeTotal)}
          delta={
            analytics
              ? { text: `${analytics.total_incidents} total`, tone: "muted" }
              : undefined
          }
          caption={activeTotal > 0 ? critHigh + medLow : "No active incidents"}
        />
        <Kpi
          title="Mean Time to Detect"
          icon={<TargetIcon />}
          value={
            analytics?.mttd_hours != null
              ? `${analytics.mttd_hours.toFixed(1)}h`
              : "—"
          }
          caption={analytics?.mttd_hours != null ? "Based on recent incidents" : "No data yet"}
        />
        <Kpi
          title="Mean Time to Resolve"
          icon={<CheckCircleIcon />}
          value={
            analytics?.mttr_hours != null
              ? `${analytics.mttr_hours.toFixed(1)}h`
              : "—"
          }
          delta={
            analytics
              ? { text: `${analytics.resolved_incidents} resolved`, tone: "muted" }
              : undefined
          }
          caption={analytics?.mttr_hours != null ? "Based on resolved incidents" : "No data yet"}
        />
        <Kpi
          title="AI Auto-Investigated"
          icon={<SparkIcon />}
          value={
            analytics?.investigation_rate != null
              ? `${analytics.investigation_rate}%`
              : "—"
          }
          valuePositive={
            analytics?.investigation_rate != null && analytics.investigation_rate > 50
          }
          delta={
            analytics
              ? {
                  text: `${analytics.investigated_count} / ${analytics.total_incidents}`,
                  tone: "muted",
                }
              : undefined
          }
          caption={
            analytics?.investigation_rate != null
              ? "Incidents with investigations"
              : "No data yet"
          }
        />
      </div>

      {/* Trend + severity distribution */}
      <div className="dash-grid c-2-1">
        <section className="panel">
          <div className="panel-head">
            <div>
              <h2>Incident Volume Trend</h2>
              <div className="panel-sub">
                Daily incidents by severity over the past 14 days
              </div>
            </div>
            <div className="chart-legend">
              {SEV_ORDER.map((k) => (
                <span className="legend-item" key={k}>
                  <span
                    className="legend-swatch"
                    style={{ background: SEV[k].color }}
                  />
                  {SEV[k].label}
                </span>
              ))}
            </div>
          </div>
          {trend.length > 0 ? (
            <TrendChart data={trend} />
          ) : (
            <p className="muted" style={{ padding: 16 }}>
              No incident data yet. Create incidents to see the trend.
            </p>
          )}
        </section>

        <section className="panel">
          <div className="panel-head">
            <div>
              <h2>Severity Distribution</h2>
              <div className="panel-sub">
                Breakdown of {activeTotal} active incident{activeTotal !== 1 ? "s" : ""}
              </div>
            </div>
          </div>
          <SeverityDistribution counts={sevCounts} total={activeTotal} />
        </section>
      </div>

      {/* Active incidents */}
      <section className="panel">
        <div className="panel-head">
          <div>
            <h2>Active Incidents</h2>
            <div className="panel-sub">
              Prioritized by severity and investigation status
            </div>
          </div>
          <Link href="/incidents" className="btn sm">
            View All Incidents
          </Link>
        </div>
        <ActiveTable rows={activeRows} />
      </section>

      {/* Service health + activity */}
      <div className="dash-grid c-1-1">
        <section className="panel">
          <div className="panel-head">
            <div>
              <h2>Service Health</h2>
              <div className="panel-sub">
                Incident-derived health for top services
              </div>
            </div>
            <Link href="/services" className="link sm">
              All services
            </Link>
          </div>
          {svcSummaries.length > 0 ? (
            <ul className="svc-health">
              {svcSummaries.slice(0, 5).map((s) => {
                const h = serviceHealth(s);
                return (
                  <li key={s.service_name}>
                    <div>
                      <div className="svc-name">{s.service_name}</div>
                      <div className="svc-metrics">{serviceMetrics(s)}</div>
                    </div>
                    <span className={`pill health-${h}`}>
                      {h === "at-risk" ? "AT RISK" : h.toUpperCase()}
                    </span>
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="muted">
              No service data yet. Add services and incidents to see health.
            </p>
          )}
        </section>

        <section className="panel">
          <div className="panel-head">
            <div>
              <h2>Recent Activity</h2>
              <div className="panel-sub">Audit trail of agent and user actions</div>
            </div>
          </div>
          {auditEvents.length > 0 ? (
            <>
              <ul className="activity">
                {auditEvents.slice(0, 5).map((evt) => {
                  const kind = actorIcon(evt);
                  return (
                    <li key={evt.id}>
                      <span className={`activity-icon ${kind}`}>
                        <ActivityIcon kind={kind} />
                      </span>
                      <div className="activity-body">
                        <div className="activity-text">
                          <strong>{evt.actor_label ?? evt.actor_kind}</strong>{" "}
                          {evt.operation}
                          {evt.target_type && (
                            <>
                              {" "}
                              <span className="code-chip">
                                {evt.target_type}
                              </span>
                            </>
                          )}
                          {evt.message && (
                            <span className="muted"> — {evt.message}</span>
                          )}
                        </div>
                        <div className="activity-meta">
                          {new Date(evt.created_at).toLocaleTimeString()} ·{" "}
                          {evt.outcome}
                        </div>
                      </div>
                    </li>
                  );
                })}
              </ul>
              {auditEvents.length > 5 && (
                <div style={{ padding: "8px 16px 12px", textAlign: "center" }}>
                  <Link href="/investigations" style={{ color: "var(--accent)", fontSize: "0.85rem" }}>
                    View all activity
                  </Link>
                </div>
              )}
            </>
          ) : (
            <p className="muted">
              No activity yet. Actions and agent runs will appear here.
            </p>
          )}
        </section>
      </div>
    </>
  );
}

function Kpi({
  title,
  icon,
  value,
  valuePositive,
  delta,
  caption,
}: {
  title: string;
  icon: ReactElement;
  value: string;
  valuePositive?: boolean;
  delta?: { text: string; tone: "up" | "down" | "muted" };
  caption: string;
}) {
  return (
    <div className="kpi">
      <div className="kpi-head">
        <span className="kpi-title">{title}</span>
        <span className="kpi-icon">{icon}</span>
      </div>
      <div className="kpi-value">
        <span className={valuePositive ? "num pos" : "num"}>{value}</span>
        {delta && (
          <span className={`kpi-delta ${delta.tone}`}>{delta.text}</span>
        )}
      </div>
      <div className="kpi-caption">{caption}</div>
    </div>
  );
}

function TrendChart({ data }: { data: ReliabilityOverview["daily_trend"] }) {
  if (!data || data.length === 0) return null;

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

function SeverityDistribution({
  counts,
  total,
}: {
  counts: Record<SevKey, number>;
  total: number;
}) {
  const safeTotal = total || 1;
  return (
    <>
      <div className="sev-bar">
        {SEV_ORDER.map((k) =>
          counts[k] > 0 ? (
            <span
              key={k}
              style={{
                width: `${(counts[k] / safeTotal) * 100}%`,
                background: SEV[k].color,
              }}
            />
          ) : null,
        )}
      </div>
      <ul className="sev-list">
        {SEV_ORDER.map((k) => {
          const pct = total ? ((counts[k] / total) * 100).toFixed(1) : "0.0";
          return (
            <li key={k}>
              <span
                className="legend-swatch"
                style={{ background: SEV[k].color }}
              />
              <span className="sev-name">
                {SEV[k].label} ({SEV[k].priority})
              </span>
              <span className="sev-count">{counts[k]}</span>
              <span className="sev-pct">{pct}%</span>
            </li>
          );
        })}
      </ul>
    </>
  );
}

function ActiveTable({ rows }: { rows: ActiveRow[] }) {
  if (rows.length === 0) {
    return <p className="muted">No active incidents.</p>;
  }
  return (
    <table className="table">
      <thead>
        <tr>
          <th>ID</th>
          <th>Incident</th>
          <th>Severity</th>
          <th>Affected Services</th>
          <th>Status</th>
          <th>Updated</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.id}>
            <td>
              <Link href={`/incidents/${r.incidentId}`} className="link">
                {r.id}
              </Link>
            </td>
            <td>
              <strong>{r.title}</strong>
            </td>
            <td>
              <span className={`pill sev-${r.severity}`}>
                {SEV[r.severity].label.toUpperCase()}
              </span>
            </td>
            <td>
              {r.services.length ? (
                r.services.map((s) => (
                  <span className="code-chip" key={s}>
                    {s}
                  </span>
                ))
              ) : (
                <span className="muted">—</span>
              )}
            </td>
            <td>
              <span className={`inv-progress ${r.progressKind}`}>{r.progress}</span>
            </td>
            <td className="muted sm">{r.updated}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function ActivityIcon({ kind }: { kind: "agent" | "log" | "user" | "report" }) {
  switch (kind) {
    case "agent":
      return <CpuIcon size={16} />;
    case "log":
      return <FileIcon size={16} />;
    case "user":
      return <UserCheckIcon size={16} />;
    case "report":
      return <DocIcon size={16} />;
  }
}

export default function Home() {
  return (
    <AppShell>
      <DashboardContent />
    </AppShell>
  );
}
