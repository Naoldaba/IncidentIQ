"use client";

// Operations Overview dashboard (SRS §10). Canonical layout:
// docs/incidentIq-dashboard.png — KPI row, incident-volume trend, severity
// distribution, active-incident table, service health, and an agent/responder
// activity feed.
//
// Live backing: open-incident count, severity distribution, the active-incident
// table, and the 14-day trend are derived from /api/incidents when data exists.
// Reliability metrics (MTTD/MTTR), AI auto-investigation rate, per-service
// telemetry and the activity feed have no backend source yet (they arrive with
// anomaly detection, the knowledge loop, and metrics adapters in later phases),
// so they render representative sample values until those services land. When no
// incidents are returned, every panel falls back to the sample so the dashboard
// is always demonstrable (SRS §8.1).

import Link from "next/link";
import { ReactElement, useEffect, useMemo, useState } from "react";

import { Incident, ReliabilityOverview, apiFetch } from "../lib/api";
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

// ------------------------------------------------------------------ //
// Severity palette (shared with globals.css tokens).
// ------------------------------------------------------------------ //
const SEV = {
  critical: { label: "Critical", color: "var(--sev-critical)", priority: "P1" },
  high: { label: "High", color: "var(--sev-high)", priority: "P2" },
  medium: { label: "Medium", color: "var(--sev-medium)", priority: "P3" },
  low: { label: "Low", color: "var(--sev-low)", priority: "P4" },
} as const;

type SevKey = keyof typeof SEV;
const SEV_ORDER: SevKey[] = ["critical", "high", "medium", "low"];

// ------------------------------------------------------------------ //
// Sample data — mirrors the reference mockup exactly. Used as the fallback
// whenever a panel has no live source.
// ------------------------------------------------------------------ //

type ActiveRow = {
  id: string;
  title: string;
  severity: SevKey;
  services: string[];
  progress: string;
  progressKind: "running" | "ready" | "triaged" | "monitoring";
  updated: string;
};

const SAMPLE_ACTIVE: ActiveRow[] = [
  {
    id: "INC-4821",
    title: "Checkout API 504 Gateway Timeouts",
    severity: "critical",
    services: ["payments-gateway", "checkout-api"],
    progress: "Running (78%)",
    progressKind: "running",
    updated: "4m ago",
  },
  {
    id: "INC-4820",
    title: "Kafka Consumer Lag on Order Events",
    severity: "critical",
    services: ["order-events-worker"],
    progress: "Ready (91%)",
    progressKind: "ready",
    updated: "18m ago",
  },
  {
    id: "INC-4818",
    title: "Elevated Redis Cache Evictions (us-east-1)",
    severity: "high",
    services: ["session-cache", "auth-token-service"],
    progress: "Running (45%)",
    progressKind: "running",
    updated: "34m ago",
  },
  {
    id: "INC-4815",
    title: "Webhook Delivery Retry Queue Growth",
    severity: "high",
    services: ["notifications-dispatcher"],
    progress: "Triaged",
    progressKind: "triaged",
    updated: "1h 12m ago",
  },
  {
    id: "INC-4812",
    title: "Read Replica Replication Delay > 800ms",
    severity: "medium",
    services: ["catalog-db-replica"],
    progress: "Monitoring",
    progressKind: "monitoring",
    updated: "2h 05m ago",
  },
];

const SAMPLE_SEV: Record<SevKey, number> = {
  critical: 2,
  high: 5,
  medium: 4,
  low: 3,
};

// 14 days of {critical, high, medium, low} counts, oldest → newest (today last).
const SAMPLE_TREND: [number, number, number, number][] = [
  [1, 2, 2, 1],
  [1, 1, 3, 2],
  [2, 2, 2, 3],
  [1, 3, 1, 2],
  [0, 2, 3, 1],
  [2, 3, 2, 2],
  [1, 2, 4, 3],
  [1, 1, 2, 1],
  [2, 2, 3, 2],
  [1, 3, 2, 3],
  [2, 4, 3, 2],
  [1, 2, 2, 1],
  [2, 3, 4, 3],
  [2, 5, 4, 3],
];

type Health = "healthy" | "at-risk" | "degraded";
const SAMPLE_HEALTH: { name: string; metrics: string; health: Health }[] = [
  { name: "payments-gateway", metrics: "P99: 1,840ms · Error rate: 4.2%", health: "degraded" },
  { name: "order-events-worker", metrics: "Lag: 42,100 msgs · Throughput: 890/s", health: "degraded" },
  { name: "session-cache", metrics: "Hit ratio: 82.4% · Mem: 94%", health: "at-risk" },
  { name: "auth-token-service", metrics: "P99: 42ms · Error rate: 0.01%", health: "healthy" },
  { name: "catalog-search", metrics: "P99: 68ms · Error rate: 0.02%", health: "healthy" },
];

type Activity = {
  icon: "agent" | "log" | "user" | "report";
  text: ReactElement;
  meta: string;
};
const SAMPLE_ACTIVITY: Activity[] = [
  {
    icon: "agent",
    text: (
      <>
        Root-Cause Agent correlated <IncRef id="INC-4821" /> with deploy{" "}
        <span className="mono">v2.14.0</span>
      </>
    ),
    meta: "14:32:08 · Confidence 86%",
  },
  {
    icon: "log",
    text: (
      <>
        Log Analyzer detected <span className="mono">HikariPool-1</span> connection
        exhaustion on <span className="mono">payments-db-01</span>
      </>
    ),
    meta: "14:28:41 · 1,420 error events",
  },
  {
    icon: "user",
    text: (
      <>
        Marcus Chen acknowledged <IncRef id="INC-4820" /> and assigned Investigation
        #892
      </>
    ),
    meta: "14:19:12 · On-call Primary",
  },
  {
    icon: "report",
    text: (
      <>
        Postmortem draft generated for <IncRef id="INC-4809" /> (CDN TLS Handshake
        Spike)
      </>
    ),
    meta: "14:04:55 · Ready for review",
  },
];

// ------------------------------------------------------------------ //
// Helpers
// ------------------------------------------------------------------ //

function IncRef({ id }: { id: string }) {
  return (
    <Link href="/incidents" className="link">
      {id}
    </Link>
  );
}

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

// Build the active-incident rows from live data (open incidents, most recent).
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

function trendFromIncidents(
  incidents: Incident[],
): [number, number, number, number][] {
  const days: [number, number, number, number][] = Array.from(
    { length: 14 },
    () => [0, 0, 0, 0],
  );
  const now = new Date();
  const start = new Date(now);
  start.setHours(0, 0, 0, 0);
  start.setDate(start.getDate() - 13);
  for (const inc of incidents) {
    const t = new Date(inc.first_seen_at ?? inc.created_at).getTime();
    if (Number.isNaN(t)) continue;
    const idx = Math.floor((t - start.getTime()) / 86400000);
    if (idx < 0 || idx > 13) continue;
    const col = SEV_ORDER.indexOf(sevKey(inc.severity));
    days[idx][col] += 1;
  }
  return days;
}

// ------------------------------------------------------------------ //
// Dashboard
// ------------------------------------------------------------------ //

function DashboardContent() {
  const { token } = useAuth();
  const [incidents, setIncidents] = useState<Incident[] | null>(null);
  const [analytics, setAnalytics] = useState<ReliabilityOverview | null>(null);

  useEffect(() => {
    if (!token) return;
    apiFetch<Incident[]>("/api/incidents", { token })
      .then(setIncidents)
      .catch(() => setIncidents([]));
    apiFetch<ReliabilityOverview>("/api/analytics/overview?days=7", { token })
      .then(setAnalytics)
      .catch(() => {});
  }, [token]);

  const hasLive = (incidents?.length ?? 0) > 0;

  const activeRows = useMemo(
    () => (hasLive ? toActiveRows(incidents!) : SAMPLE_ACTIVE),
    [hasLive, incidents],
  );

  const sevCounts = useMemo(
    () => (hasLive ? severityCounts(incidents!) : SAMPLE_SEV),
    [hasLive, incidents],
  );

  const trend = useMemo(() => {
    if (!hasLive) return SAMPLE_TREND;
    const t = trendFromIncidents(incidents!);
    const total = t.reduce((s, d) => s + d[0] + d[1] + d[2] + d[3], 0);
    return total > 0 ? t : SAMPLE_TREND;
  }, [hasLive, incidents]);

  const activeTotal = SEV_ORDER.reduce((s, k) => s + sevCounts[k], 0);
  const critHigh = sevCounts.critical + " Critical · " + sevCounts.high + " High · ";
  const medLow = sevCounts.medium + sevCounts.low + " Med/Low";

  return (
    <>
      {/* KPI row */}
      <div className="kpi-grid">
        <Kpi
          title="Active Incidents"
          icon={<AlertCircleIcon />}
          value={String(activeTotal)}
          delta={{ text: "-3 today", tone: "down" }}
          caption={critHigh + medLow}
        />
        <Kpi
          title="Mean Time to Detect"
          icon={<TargetIcon />}
          value="2m 18s"
          delta={{ text: "-14% vs 7d", tone: "up" }}
          caption="Automated anomaly trigger"
        />
        <Kpi
          title="Mean Time to Resolve"
          icon={<CheckCircleIcon />}
          value={
            analytics?.mttr_hours != null
              ? `${analytics.mttr_hours.toFixed(1)}h`
              : "24m 40s"
          }
          delta={{ text: analytics ? `${analytics.resolved_incidents} resolved` : "-19% vs 7d", tone: "up" }}
          caption="Target SLA: < 30m for P1/P2"
        />
        <Kpi
          title="AI Auto-Investigated"
          icon={<SparkIcon />}
          value="92.8%"
          valuePositive
          delta={{ text: "13 / 14", tone: "muted" }}
          caption="84% avg confidence"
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
          <TrendChart data={trend} />
        </section>

        <section className="panel">
          <div className="panel-head">
            <div>
              <h2>Severity Distribution</h2>
              <div className="panel-sub">
                Breakdown of {activeTotal} active incidents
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
              Prioritized by severity and live AI investigation progress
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
                Tier-1 production services · real-time telemetry
              </div>
            </div>
            <Link href="/services" className="link sm">
              All services
            </Link>
          </div>
          <ul className="svc-health">
            {SAMPLE_HEALTH.map((s) => (
              <li key={s.name}>
                <div>
                  <div className="svc-name">{s.name}</div>
                  <div className="svc-metrics">{s.metrics}</div>
                </div>
                <span className={`pill health-${s.health}`}>
                  {s.health === "at-risk"
                    ? "AT RISK"
                    : s.health.toUpperCase()}
                </span>
              </li>
            ))}
          </ul>
        </section>

        <section className="panel">
          <div className="panel-head">
            <div>
              <h2>Recent Activity</h2>
              <div className="panel-sub">AI agent findings and responder actions</div>
            </div>
            <span className="muted sm">UTC</span>
          </div>
          <ul className="activity">
            {SAMPLE_ACTIVITY.map((a, idx) => (
              <li key={idx}>
                <span className={`activity-icon ${a.icon}`}>
                  <ActivityIcon kind={a.icon} />
                </span>
                <div className="activity-body">
                  <div className="activity-text">{a.text}</div>
                  <div className="activity-meta">{a.meta}</div>
                </div>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </>
  );
}

// ------------------------------------------------------------------ //
// Pieces
// ------------------------------------------------------------------ //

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
  delta: { text: string; tone: "up" | "down" | "muted" };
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
        <span className={`kpi-delta ${delta.tone}`}>{delta.text}</span>
      </div>
      <div className="kpi-caption">{caption}</div>
    </div>
  );
}

function TrendChart({ data }: { data: [number, number, number, number][] }) {
  const W = 700;
  const H = 200;
  const padTop = 12;
  const baseline = H - 6;
  const usableH = baseline - padTop;
  const slot = W / data.length;
  const barW = Math.min(30, slot * 0.62);

  const max = Math.max(1, ...data.map((d) => d[0] + d[1] + d[2] + d[3]));

  return (
    <>
      <svg
        className="chart"
        viewBox={`0 0 ${W} ${H}`}
        preserveAspectRatio="none"
        role="img"
        aria-label="Stacked bar chart of daily incident counts by severity over 14 days"
      >
        {data.map((day, i) => {
          const x = i * slot + (slot - barW) / 2;
          let y = baseline;
          // Stack bottom → top: critical, high, medium, low.
          return (
            <g key={i}>
              {SEV_ORDER.map((k, si) => {
                const count = day[si];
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
        <span>Nov 14</span>
        <span>Nov 20</span>
        <span>Nov 27 (Today)</span>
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
    return <p className="muted">No active incidents. 🎉</p>;
  }
  return (
    <table className="table">
      <thead>
        <tr>
          <th>ID</th>
          <th>Incident</th>
          <th>Severity</th>
          <th>Affected Services</th>
          <th>Investigation</th>
          <th>Updated</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.id}>
            <td>
              <Link href="/incidents" className="link">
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

function ActivityIcon({ kind }: { kind: Activity["icon"] }) {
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
