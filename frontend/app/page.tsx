"use client";

import { useEffect, useState } from "react";

// Phase 0 base dashboard shell (SRS §10). This is a skeleton that confirms the
// frontend is wired to the API; real screens (incident list, investigation
// trace, service map, etc.) arrive in later phases. Secrets never reach the
// browser — the API returns provider *configuration booleans only* (NFR-01).

const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

type Status = {
  api: string;
  env: string;
  database: string;
  version: string;
  providers: Record<string, boolean>;
};

export default function Home() {
  const [status, setStatus] = useState<Status | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch(`${API_BASE}/api/status`)
      .then((r) => {
        if (!r.ok) throw new Error(`API responded ${r.status}`);
        return r.json();
      })
      .then(setStatus)
      .catch((e) => setError(String(e)));
  }, []);

  return (
    <main className="shell">
      <div className="brand">
        <h1>IncidentIQ</h1>
        <span className="tag">Phase 0 — skeleton</span>
      </div>
      <p className="sub">
        Autonomous incident intelligence platform. This shell confirms the
        frontend, API, and database are wired together.
      </p>

      <section className="panel">
        <h2>System status</h2>
        {error && (
          <div className="row">
            <span>API connection</span>
            <span className="pill warn">unreachable</span>
          </div>
        )}
        {!error && !status && (
          <div className="row">
            <span>API connection</span>
            <span className="pill off">checking…</span>
          </div>
        )}
        {status && (
          <>
            <StatusRow label="API" value={status.api === "ok"} />
            <StatusRow label="Database" value={status.database === "ok"} />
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
        {error && (
          <p className="muted">
            Could not reach {API_BASE}. Start the API with{" "}
            <code>uvicorn app.main:app --port 8000</code> from{" "}
            <code>./backend</code>.
          </p>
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
            Providers are optional in Phase 0 — the system is demonstrable with
            mock fixtures and manual event entry (SRS §8.1).
          </p>
        </section>
      )}
    </main>
  );
}

function StatusRow({ label, value }: { label: string; value: boolean }) {
  return (
    <div className="row">
      <span>{label}</span>
      <span className={`pill ${value ? "ok" : "warn"}`}>
        {value ? "ok" : "unavailable"}
      </span>
    </div>
  );
}
