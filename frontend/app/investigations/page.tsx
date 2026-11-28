"use client";

// Investigations listing. Shows all workspace investigations with status,
// budget usage, and links to the per-run trace at /investigations/[id].

import Link from "next/link";
import { useEffect, useState } from "react";

import { Investigation, apiFetch } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { AppShell } from "../../components/AppShell";

function relativeTime(iso: string): string {
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "";
  const diff = Math.max(0, Date.now() - then);
  const m = Math.floor(diff / 60000);
  if (m < 1) return "just now";
  if (m < 60) return `${m}m ago`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h ago`;
  const d = Math.floor(h / 24);
  return `${d}d ago`;
}

function statusClass(status: string): string {
  switch (status) {
    case "Completed":
      return "inv-completed";
    case "Running":
    case "Planning":
      return "inv-running";
    case "Failed":
      return "inv-failed";
    case "Cancelled":
      return "inv-cancelled";
    default:
      return "inv-queued";
  }
}

function InvestigationsContent() {
  const { token } = useAuth();
  const [investigations, setInvestigations] = useState<Investigation[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!token) return;
    apiFetch<Investigation[]>("/api/investigations?limit=100", { token })
      .then(setInvestigations)
      .catch(() => setInvestigations([]))
      .finally(() => setLoading(false));
  }, [token]);

  if (loading) {
    return <p className="muted">Loading investigations…</p>;
  }

  if (investigations.length === 0) {
    return (
      <section className="panel">
        <p className="muted">
          No investigations yet. Investigations are created when incidents are
          processed by the orchestrator.
        </p>
        <p style={{ marginTop: 12 }}>
          <Link href="/incidents" className="btn sm">
            Go to Incidents
          </Link>
        </p>
      </section>
    );
  }

  return (
    <section className="panel">
      <div className="panel-head">
        <div>
          <h2>All Investigations</h2>
          <div className="panel-sub">
            {investigations.length} investigation run{investigations.length !== 1 ? "s" : ""}
          </div>
        </div>
      </div>
      <table className="table">
        <thead>
          <tr>
            <th>Run</th>
            <th>Status</th>
            <th>Strategy</th>
            <th>Iterations</th>
            <th>Model Calls</th>
            <th>Started</th>
            <th>Incident</th>
          </tr>
        </thead>
        <tbody>
          {investigations.map((inv) => (
            <tr key={inv.id}>
              <td>
                <Link href={`/investigations/${inv.id}`} className="link">
                  #{inv.run_number}
                </Link>
              </td>
              <td>
                <span className={`pill ${statusClass(inv.status)}`}>
                  {inv.status.toUpperCase()}
                </span>
              </td>
              <td className="muted sm">
                {inv.plan?.strategy ?? "—"}
              </td>
              <td>
                {inv.iterations_used} / {inv.max_iterations}
              </td>
              <td>
                {inv.model_calls_used} / {inv.max_model_calls}
              </td>
              <td className="muted sm">
                {inv.started_at ? relativeTime(inv.started_at) : "pending"}
              </td>
              <td>
                <Link
                  href={`/incidents/${inv.incident_id}`}
                  className="link"
                >
                  {inv.incident_id.slice(0, 8)}
                </Link>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

export default function InvestigationsPage() {
  return (
    <AppShell>
      <InvestigationsContent />
    </AppShell>
  );
}
