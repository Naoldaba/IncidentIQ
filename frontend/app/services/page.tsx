"use client";

// Service settings screen (SRS §10, FR-02, FR-17). Register and manage monitored
// services (with optional repository mapping) and record manual dependency
// relationships between them. All calls are workspace-scoped and authenticated.

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";

import {
  ApiError,
  Service,
  ServiceDependency,
  apiFetch,
} from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { AppShell } from "../../components/AppShell";

const CRITICALITY = ["", "low", "medium", "high", "critical"];

type ServiceForm = {
  name: string;
  environment: string;
  description: string;
  repo_full_name: string;
  repo_url: string;
  criticality: string;
};

const EMPTY_FORM: ServiceForm = {
  name: "",
  environment: "production",
  description: "",
  repo_full_name: "",
  repo_url: "",
  criticality: "",
};

function ServicesContent() {
  const { token } = useAuth();
  const [services, setServices] = useState<Service[]>([]);
  const [dependencies, setDependencies] = useState<ServiceDependency[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    if (!token) return;
    try {
      const [svc, deps] = await Promise.all([
        apiFetch<Service[]>("/api/services", { token }),
        apiFetch<ServiceDependency[]>("/api/dependencies", { token }),
      ]);
      setServices(svc);
      setDependencies(deps);
      setLoadError(null);
    } catch (err) {
      setLoadError(err instanceof ApiError ? err.message : "Failed to load.");
    }
  }, [token]);

  useEffect(() => {
    reload();
  }, [reload]);

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Services</h1>
          <p className="sub">
            Register monitored services and map their dependencies (FR-02, FR-17).
          </p>
        </div>
      </div>

      {loadError && <div className="alert">{loadError}</div>}

      <ServiceEditor token={token} onSaved={reload} />
      <ServiceList services={services} token={token} onChanged={reload} />
      <DependencyEditor
        services={services}
        dependencies={dependencies}
        token={token}
        onChanged={reload}
      />
    </>
  );
}

function ServiceEditor({
  token,
  onSaved,
}: {
  token: string | null;
  onSaved: () => void;
}) {
  const [form, setForm] = useState<ServiceForm>(EMPTY_FORM);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  function set<K extends keyof ServiceForm>(key: K, value: ServiceForm[K]) {
    setForm((f) => ({ ...f, [key]: value }));
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!token) return;
    setError(null);
    setSaving(true);
    try {
      await apiFetch<Service>("/api/services", {
        method: "POST",
        token,
        body: {
          name: form.name.trim(),
          environment: form.environment.trim(),
          description: form.description.trim() || null,
          repo_full_name: form.repo_full_name.trim() || null,
          repo_url: form.repo_url.trim() || null,
          criticality: form.criticality || null,
        },
      });
      setForm(EMPTY_FORM);
      onSaved();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save service.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="panel">
      <h2>Register a service</h2>
      <form onSubmit={onSubmit} className="form grid2">
        <label className="field">
          <span>Name</span>
          <input
            value={form.name}
            onChange={(e) => set("name", e.target.value)}
            required
            placeholder="checkout-api"
          />
        </label>
        <label className="field">
          <span>Environment</span>
          <input
            value={form.environment}
            onChange={(e) => set("environment", e.target.value)}
            required
            placeholder="production"
          />
        </label>
        <label className="field span2">
          <span>Description (optional)</span>
          <input
            value={form.description}
            onChange={(e) => set("description", e.target.value)}
            placeholder="What this service does"
          />
        </label>
        <label className="field">
          <span>Repository (owner/repo, optional)</span>
          <input
            value={form.repo_full_name}
            onChange={(e) => set("repo_full_name", e.target.value)}
            placeholder="acme/checkout"
          />
        </label>
        <label className="field">
          <span>Repository URL (optional)</span>
          <input
            value={form.repo_url}
            onChange={(e) => set("repo_url", e.target.value)}
            placeholder="https://github.com/acme/checkout"
          />
        </label>
        <label className="field">
          <span>Criticality (optional)</span>
          <select
            value={form.criticality}
            onChange={(e) => set("criticality", e.target.value)}
          >
            {CRITICALITY.map((c) => (
              <option key={c || "none"} value={c}>
                {c === "" ? "— none —" : c}
              </option>
            ))}
          </select>
        </label>

        {error && <div className="alert span2">{error}</div>}
        <div className="span2">
          <button className="btn primary" type="submit" disabled={saving}>
            {saving ? "Saving…" : "Add service"}
          </button>
        </div>
      </form>
    </section>
  );
}

function ServiceList({
  services,
  token,
  onChanged,
}: {
  services: Service[];
  token: string | null;
  onChanged: () => void;
}) {
  async function remove(id: string) {
    if (!token) return;
    if (!confirm("Delete this service? Its dependency links are also removed."))
      return;
    try {
      await apiFetch(`/api/services/${id}`, { method: "DELETE", token });
      onChanged();
    } catch {
      /* reload will surface state */
      onChanged();
    }
  }

  if (services.length === 0) {
    return (
      <section className="panel">
        <h2>Registered services</h2>
        <p className="muted">No services yet. Add one above.</p>
      </section>
    );
  }

  return (
    <section className="panel">
      <h2>Registered services ({services.length})</h2>
      <table className="table">
        <thead>
          <tr>
            <th>Name</th>
            <th>Environment</th>
            <th>Repository</th>
            <th>Criticality</th>
            <th aria-label="actions"></th>
          </tr>
        </thead>
        <tbody>
          {services.map((s) => (
            <tr key={s.id}>
              <td>
                <strong>{s.name}</strong>
                {s.description && <div className="muted sm">{s.description}</div>}
              </td>
              <td>
                <span className="pill">{s.environment}</span>
              </td>
              <td>{s.repo_full_name ?? <span className="muted">—</span>}</td>
              <td>
                {s.criticality ? (
                  <span className={`pill crit-${s.criticality}`}>
                    {s.criticality}
                  </span>
                ) : (
                  <span className="muted">—</span>
                )}
              </td>
              <td className="right">
                <button className="btn ghost sm" onClick={() => remove(s.id)}>
                  Delete
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function DependencyEditor({
  services,
  dependencies,
  token,
  onChanged,
}: {
  services: Service[];
  dependencies: ServiceDependency[];
  token: string | null;
  onChanged: () => void;
}) {
  const [source, setSource] = useState("");
  const [target, setTarget] = useState("");
  const [depType, setDepType] = useState("sync-api");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const nameById = useMemo(() => {
    const map = new Map<string, string>();
    for (const s of services) map.set(s.id, `${s.name} (${s.environment})`);
    return map;
  }, [services]);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!token) return;
    setError(null);
    if (!source || !target) {
      setError("Choose both a source and a target service.");
      return;
    }
    if (source === target) {
      setError("A service cannot depend on itself.");
      return;
    }
    setSaving(true);
    try {
      await apiFetch<ServiceDependency>("/api/dependencies", {
        method: "POST",
        token,
        body: {
          source_service_id: source,
          target_service_id: target,
          dependency_type: depType.trim() || "depends-on",
        },
      });
      setSource("");
      setTarget("");
      onChanged();
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Could not add dependency.",
      );
    } finally {
      setSaving(false);
    }
  }

  async function remove(id: string) {
    if (!token) return;
    try {
      await apiFetch(`/api/dependencies/${id}`, { method: "DELETE", token });
    } finally {
      onChanged();
    }
  }

  return (
    <section className="panel">
      <h2>Service dependencies</h2>
      <p className="muted">
        Record which service depends on which (directed: source → target). Used
        for correlation and risk in later phases. Manual entry only (SRS §13).
      </p>

      {services.length < 2 ? (
        <p className="muted">Register at least two services to add a dependency.</p>
      ) : (
        <form onSubmit={onSubmit} className="form grid3">
          <label className="field">
            <span>Source (depends on →)</span>
            <select value={source} onChange={(e) => setSource(e.target.value)}>
              <option value="">— select —</option>
              {services.map((s) => (
                <option key={s.id} value={s.id}>
                  {nameById.get(s.id)}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Target</span>
            <select value={target} onChange={(e) => setTarget(e.target.value)}>
              <option value="">— select —</option>
              {services.map((s) => (
                <option key={s.id} value={s.id}>
                  {nameById.get(s.id)}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Type</span>
            <input
              value={depType}
              onChange={(e) => setDepType(e.target.value)}
              placeholder="sync-api"
            />
          </label>
          {error && <div className="alert span3">{error}</div>}
          <div className="span3">
            <button className="btn primary" type="submit" disabled={saving}>
              {saving ? "Saving…" : "Add dependency"}
            </button>
          </div>
        </form>
      )}

      {dependencies.length > 0 && (
        <table className="table" style={{ marginTop: 16 }}>
          <thead>
            <tr>
              <th>Source</th>
              <th>Target</th>
              <th>Type</th>
              <th aria-label="actions"></th>
            </tr>
          </thead>
          <tbody>
            {dependencies.map((d) => (
              <tr key={d.id}>
                <td>{nameById.get(d.source_service_id) ?? "—"}</td>
                <td>{nameById.get(d.target_service_id) ?? "—"}</td>
                <td>
                  <span className="pill">{d.dependency_type}</span>
                </td>
                <td className="right">
                  <button className="btn ghost sm" onClick={() => remove(d.id)}>
                    Remove
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

export default function ServicesPage() {
  return (
    <AppShell>
      <ServicesContent />
    </AppShell>
  );
}
