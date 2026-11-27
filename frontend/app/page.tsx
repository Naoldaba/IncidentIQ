"use client";

// Overview dashboard (SRS §10). Phase 1 shows the signed-in workspace, live
// system/integration status, and entry points to the service catalog. Incident
// list, investigation trace, and the service map arrive in later phases.

import Link from "next/link";
import { useEffect, useState } from "react";

import { apiFetch, Incident, Service, SystemStatus } from "../lib/api";
import { useAuth } from "../lib/auth";
import { AppShell } from "../components/AppShell";

function DashboardContent() {
  const { user, token } = useAuth();
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [statusError, setStatusError] = useState(false);
  const [serviceCount, setServiceCount] = useState<number | null>(null);
  const [incidents, setIncidents] = useState<Incident[] | null>(null);

  useEffect(() => {
    apiFetch<SystemStatus>("/api/status")
      .then(setStatus)
      .catch(() => setStatusError(true));
  }, []);

  useEffect(() => {
    if (!token) return;
    apiFetch<Service[]>("/api/services", { token })
      .then((s) => setServiceCount(s.length))
      .catch(() => setServiceCount(null));
    apiFetch<Incident[]>("/api/incidents", { token })
      .then(setIncidents)
      .catch(() => setIncidents(null));
  }, [token]);

  const openIncidents =
    incidents?.filter((i) => i.status !== "Resolved" && i.status !== "Closed") ?? [];

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Dashboard</h1>
          <p className="sub">
            Signed in as {user?.name} ({user?.role})
          </p>
        </div>
      </div>

      <section className="panel">
        <div className="panel-head">
          <h2>Incidents</h2>
          <Link href="/incidents" className="btn ghost sm">
            View incidents
          </Link>
        </div>
        <div className="row">
          <span>Open incidents</span>
          <span className="pill warn">
            {incidents === null ? "—" : openIncidents.length}
          </span>
        </div>
        <div className="row">
          <span>Total tracked</span>
          <span className="pill">{incidents === null ? "—" : incidents.length}</span>
        </div>
        <p className="muted">
          Incidents are grouped from Sentry webhooks and manual entry, then
          investigated by the agent workflow in later phases.
        </p>
      </section>

      <section className="panel">
        <div className="panel-head">
          <h2>Service catalog</h2>
          <Link href="/services" className="btn ghost sm">
            Manage services
          </Link>
        </div>
        <div className="row">
          <span>Registered services</span>
          <span className="pill">
            {serviceCount === null ? "—" : serviceCount}
          </span>
        </div>
        <p className="muted">
          Register the services you monitor and map their dependencies. Event
          intake and investigations build on this catalog in later phases.
        </p>
      </section>

      <section className="panel">
        <h2>System status</h2>
        {statusError && (
          <div className="row">
            <span>API connection</span>
            <span className="pill warn">unreachable</span>
          </div>
        )}
        {!statusError && !status && (
          <div className="row">
            <span>API connection</span>
            <span className="pill off">checking…</span>
          </div>
        )}
        {status && (
          <>
            <StatusRow label="API" ok={status.api === "ok"} />
            <StatusRow label="Database" ok={status.database === "ok"} />
            <div className="row">
              <span>Environment</span>
              <span className="pill">{status.env}</span>
            </div>
            <div className="row">
              <span>Version</span>
              <span className="pill">{status.version}</span>
            </div>
          </>
        )}
      </section>

      {status && (
        <section className="panel">
          <h2>Integrations</h2>
          {Object.entries(status.providers).map(([name, on]) => (
            <div className="row" key={name}>
              <span style={{ textTransform: "capitalize" }}>{name}</span>
              <span className={`pill ${on ? "ok" : "off"}`}>
                {on ? "configured" : "not configured"}
              </span>
            </div>
          ))}
          <p className="muted">
            Providers are optional — the system is demonstrable with mock
            fixtures and manual event entry (SRS §8.1).
          </p>
        </section>
      )}
    </>
  );
}

function StatusRow({ label, ok }: { label: string; ok: boolean }) {
  return (
    <div className="row">
      <span>{label}</span>
      <span className={`pill ${ok ? "ok" : "warn"}`}>
        {ok ? "ok" : "unavailable"}
      </span>
    </div>
  );
}

export default function Home() {
  return (
    <AppShell>
      <DashboardContent />
    </AppShell>
  );
}
