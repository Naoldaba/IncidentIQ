"use client";

// Incident list screen (SRS §10, FR-37). Lists grouped incidents with
// search/filter by service, environment, status, severity, and free text, plus
// a manual event-entry form (§4.3) so incidents can be created without a live
// Sentry integration (AC-2). Clicking a row opens the incident detail.

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";

import {
  ApiError,
  Incident,
  INCIDENT_STATUSES,
  IntakeResult,
  SEVERITIES,
  Service,
  apiFetch,
} from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { AppShell } from "../../components/AppShell";

type Filters = {
  service: string;
  environment: string;
  status: string;
  severity: string;
  q: string;
};

const EMPTY_FILTERS: Filters = {
  service: "",
  environment: "",
  status: "",
  severity: "",
  q: "",
};

function buildQuery(f: Filters): string {
  const params = new URLSearchParams();
  if (f.service) params.set("service", f.service);
  if (f.environment) params.set("environment", f.environment);
  if (f.status) params.set("status", f.status);
  if (f.severity) params.set("severity", f.severity);
  if (f.q) params.set("q", f.q);
  const qs = params.toString();
  return qs ? `?${qs}` : "";
}

function fmt(ts: string): string {
  try {
    return new Date(ts).toLocaleString();
  } catch {
    return ts;
  }
}

function IncidentsContent() {
  const { token } = useAuth();
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [services, setServices] = useState<Service[]>([]);
  const [filters, setFilters] = useState<Filters>(EMPTY_FILTERS);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const reload = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    try {
      const data = await apiFetch<Incident[]>(
        `/api/incidents${buildQuery(filters)}`,
        { token },
      );
      setIncidents(data);
      setLoadError(null);
    } catch (err) {
      setLoadError(err instanceof ApiError ? err.message : "Failed to load incidents.");
    } finally {
      setLoading(false);
    }
  }, [token, filters]);

  useEffect(() => {
    reload();
  }, [reload]);

  useEffect(() => {
    if (!token) return;
    apiFetch<Service[]>("/api/services", { token })
      .then(setServices)
      .catch(() => setServices([]));
  }, [token]);

  const environments = useMemo(
    () => Array.from(new Set(services.map((s) => s.environment))).sort(),
    [services],
  );

  function setFilter<K extends keyof Filters>(key: K, value: Filters[K]) {
    setFilters((f) => ({ ...f, [key]: value }));
  }

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Incidents</h1>
          <p className="sub">
            Grouped from Sentry webhooks and manual entry (FR-07). Filter by
            service, environment, status, severity, or text (FR-37).
          </p>
        </div>
      </div>

      <ManualEventForm token={token} services={services} onCreated={reload} />

      <section className="panel">
        <div className="panel-head">
          <h2>Filters</h2>
          <button className="btn ghost sm" onClick={() => setFilters(EMPTY_FILTERS)}>
            Clear
          </button>
        </div>
        <div className="form grid3">
          <label className="field">
            <span>Service</span>
            <input
              value={filters.service}
              onChange={(e) => setFilter("service", e.target.value)}
              placeholder="any"
              list="service-names"
            />
            <datalist id="service-names">
              {Array.from(new Set(services.map((s) => s.name))).map((n) => (
                <option key={n} value={n} />
              ))}
            </datalist>
          </label>
          <label className="field">
            <span>Environment</span>
            <select
              value={filters.environment}
              onChange={(e) => setFilter("environment", e.target.value)}
            >
              <option value="">any</option>
              {environments.map((env) => (
                <option key={env} value={env}>
                  {env}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Status</span>
            <select
              value={filters.status}
              onChange={(e) => setFilter("status", e.target.value)}
            >
              <option value="">any</option>
              {INCIDENT_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Severity</span>
            <select
              value={filters.severity}
              onChange={(e) => setFilter("severity", e.target.value)}
            >
              <option value="">any</option>
              {SEVERITIES.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </label>
          <label className="field span2">
            <span>Search title</span>
            <input
              value={filters.q}
              onChange={(e) => setFilter("q", e.target.value)}
              placeholder="e.g. timeout"
            />
          </label>
        </div>
      </section>

      {loadError && <div className="alert">{loadError}</div>}

      <IncidentTable incidents={incidents} loading={loading} />
    </>
  );
}

function ManualEventForm({
  token,
  services,
  onCreated,
}: {
  token: string | null;
  services: Service[];
  onCreated: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [service, setService] = useState("");
  const [environment, setEnvironment] = useState("production");
  const [level, setLevel] = useState("error");
  const [description, setDescription] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!token) return;
    setError(null);
    setNotice(null);
    setSaving(true);
    try {
      const res = await apiFetch<IntakeResult>("/api/events", {
        method: "POST",
        token,
        body: {
          title: title.trim(),
          service: service.trim(),
          environment: environment.trim() || null,
          level,
          description: description.trim() || null,
        },
      });
      setNotice(
        res.incident_created
          ? "New incident created."
          : "Event grouped into an existing incident.",
      );
      setTitle("");
      setDescription("");
      onCreated();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not submit event.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="panel">
      <div className="panel-head">
        <h2>Report an event manually</h2>
        <button className="btn ghost sm" onClick={() => setOpen((o) => !o)}>
          {open ? "Hide" : "New event"}
        </button>
      </div>
      <p className="muted">
        Manual entry uses the same intake pipeline as Sentry webhooks (§4.3), so
        the system is demonstrable without a live provider.
      </p>

      {open && (
        <form onSubmit={onSubmit} className="form grid2" style={{ marginTop: 12 }}>
          <label className="field span2">
            <span>Title</span>
            <input
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              required
              placeholder="Checkout API returning 500s"
            />
          </label>
          <label className="field">
            <span>Service</span>
            <input
              value={service}
              onChange={(e) => setService(e.target.value)}
              required
              placeholder="checkout-api"
              list="manual-service-names"
            />
            <datalist id="manual-service-names">
              {Array.from(new Set(services.map((s) => s.name))).map((n) => (
                <option key={n} value={n} />
              ))}
            </datalist>
          </label>
          <label className="field">
            <span>Environment</span>
            <input
              value={environment}
              onChange={(e) => setEnvironment(e.target.value)}
              placeholder="production"
            />
          </label>
          <label className="field">
            <span>Level</span>
            <select value={level} onChange={(e) => setLevel(e.target.value)}>
              {["fatal", "error", "warning", "info", "debug"].map((l) => (
                <option key={l} value={l}>
                  {l}
                </option>
              ))}
            </select>
          </label>
          <label className="field span2">
            <span>Description (optional)</span>
            <input
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="What happened and any context"
            />
          </label>
          {error && <div className="alert span2">{error}</div>}
          {notice && <div className="row span2 muted">{notice}</div>}
          <div className="span2">
            <button className="btn primary" type="submit" disabled={saving}>
              {saving ? "Submitting…" : "Submit event"}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}

function IncidentTable({
  incidents,
  loading,
}: {
  incidents: Incident[];
  loading: boolean;
}) {
  if (loading && incidents.length === 0) {
    return (
      <section className="panel">
        <p className="muted">Loading…</p>
      </section>
    );
  }
  if (incidents.length === 0) {
    return (
      <section className="panel">
        <h2>Incidents</h2>
        <p className="muted">No incidents match. Report an event to get started.</p>
      </section>
    );
  }
  return (
    <section className="panel">
      <h2>Incidents ({incidents.length})</h2>
      <table className="table">
        <thead>
          <tr>
            <th>Title</th>
            <th>Service</th>
            <th>Severity</th>
            <th>Status</th>
            <th>Events</th>
            <th>Last seen</th>
          </tr>
        </thead>
        <tbody>
          {incidents.map((inc) => (
            <tr key={inc.id}>
              <td>
                <Link href={`/incidents/${inc.id}`} className="link">
                  <strong>{inc.title}</strong>
                </Link>
                <div className="muted sm">{inc.origin}</div>
              </td>
              <td>
                {inc.service_name}
                {inc.environment && (
                  <div className="muted sm">{inc.environment}</div>
                )}
              </td>
              <td>
                <span className={`pill crit-${inc.severity}`}>{inc.severity}</span>
              </td>
              <td>
                <span className={`pill status-${inc.status.toLowerCase()}`}>
                  {inc.status}
                </span>
              </td>
              <td>{inc.event_count}</td>
              <td className="muted sm">{fmt(inc.last_seen_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

export default function IncidentsPage() {
  return (
    <AppShell>
      <IncidentsContent />
    </AppShell>
  );
}
