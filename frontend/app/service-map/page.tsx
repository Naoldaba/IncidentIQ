"use client";

// Service map (SRS §10, FR-17). Renders registered services and their directed
// dependency relationships as a graph. Selecting a service traverses the
// dependency model (GET /api/dependencies/service/{id}) and highlights what it
// relies on (candidate upstream causes) and what relies on it (blast radius).
//
// Direction: an arrow source → target means "source depends on target".
//
// Incident-involvement highlighting (SRS §10) is wired in Phase 4 once incidents
// reference services: the same selection mechanism will be driven by a selected
// incident's service instead of a click.

import { useCallback, useEffect, useMemo, useState } from "react";

import {
  AnomalyRecord,
  ApiError,
  DependencyGraph,
  GraphNode,
  Incident,
  ServiceNeighborhood,
  apiFetch,
} from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { AppShell } from "../../components/AppShell";

// SVG canvas geometry (a fixed viewBox scaled responsively to the container).
const VIEW_W = 800;
const VIEW_H = 520;
const NODE_R = 34;

type Point = { x: number; y: number };

/** Deterministic circular layout so the same graph always renders the same way. */
function layout(nodes: GraphNode[]): Map<string, Point> {
  const positions = new Map<string, Point>();
  const cx = VIEW_W / 2;
  const cy = VIEW_H / 2;
  const n = nodes.length;
  if (n === 1) {
    positions.set(nodes[0].id, { x: cx, y: cy });
    return positions;
  }
  const radius = Math.min(VIEW_W, VIEW_H) / 2 - NODE_R - 24;
  nodes.forEach((node, i) => {
    const angle = -Math.PI / 2 + (i * 2 * Math.PI) / n;
    positions.set(node.id, {
      x: cx + radius * Math.cos(angle),
      y: cy + radius * Math.sin(angle),
    });
  });
  return positions;
}

function shorten(label: string, max = 13): string {
  return label.length > max ? `${label.slice(0, max - 1)}…` : label;
}

function ServiceMapContent() {
  const { token } = useAuth();
  const [graph, setGraph] = useState<DependencyGraph | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [hood, setHood] = useState<ServiceNeighborhood | null>(null);

  // Phase 9: incident-involvement + anomaly highlighting per service node.
  const [incidentServices, setIncidentServices] = useState<Map<string, number>>(new Map());
  const [anomalyServices, setAnomalyServices] = useState<Set<string>>(new Set());

  const reload = useCallback(async () => {
    if (!token) return;
    try {
      const g = await apiFetch<DependencyGraph>("/api/dependencies/graph", { token });
      setGraph(g);
      setLoadError(null);
    } catch (err) {
      setLoadError(err instanceof ApiError ? err.message : "Failed to load graph.");
    }
    // Fetch incident and anomaly signals for node colouring.
    apiFetch<Incident[]>("/api/incidents", { token })
      .then((list) => {
        const open = list.filter(
          (i) => i.status !== "Resolved" && i.status !== "Closed",
        );
        const counts = new Map<string, number>();
        for (const inc of open) {
          if (inc.service_name) counts.set(inc.service_name, (counts.get(inc.service_name) ?? 0) + 1);
        }
        setIncidentServices(counts);
      })
      .catch(() => {});
    apiFetch<AnomalyRecord[]>("/api/anomalies?status=detected", { token })
      .then((list) => setAnomalyServices(new Set(list.map((a) => a.service_name))))
      .catch(() => {});
  }, [token]);

  useEffect(() => {
    reload();
  }, [reload]);

  // Traverse the selected service's neighbourhood (FR-17).
  useEffect(() => {
    if (!token || !selectedId) {
      setHood(null);
      return;
    }
    let active = true;
    apiFetch<ServiceNeighborhood>(`/api/dependencies/service/${selectedId}`, { token })
      .then((h) => {
        if (active) setHood(h);
      })
      .catch(() => {
        if (active) setHood(null);
      });
    return () => {
      active = false;
    };
  }, [token, selectedId]);

  const nameById = useMemo(() => {
    const map = new Map<string, string>();
    for (const n of graph?.nodes ?? []) map.set(n.id, `${n.name} (${n.environment})`);
    return map;
  }, [graph]);

  const positions = useMemo(() => layout(graph?.nodes ?? []), [graph]);

  // Reachable sets for highlighting (full transitive reach = blast radius / cause scope).
  const dependencyIds = useMemo(
    () => new Set((hood?.transitive_dependencies ?? []).map((d) => d.id)),
    [hood],
  );
  const dependentIds = useMemo(
    () => new Set((hood?.transitive_dependents ?? []).map((d) => d.id)),
    [hood],
  );
  // The whole connected lineage of the selection, used to light up edges.
  const lineage = useMemo(() => {
    const s = new Set<string>(dependencyIds);
    for (const id of dependentIds) s.add(id);
    if (selectedId) s.add(selectedId);
    return s;
  }, [dependencyIds, dependentIds, selectedId]);

  function nodeClass(id: string, name: string): string {
    const base =
      id === selectedId
        ? "svc-node selected"
        : dependencyIds.has(id)
          ? "svc-node dependency"
          : dependentIds.has(id)
            ? "svc-node dependent"
            : "svc-node";
    const incCount = incidentServices.get(name) ?? 0;
    const hasAnomaly = anomalyServices.has(name);
    if (incCount > 0 || hasAnomaly) return `${base} involved`;
    return base;
  }

  const hasGraph = graph && graph.nodes.length > 0;

  return (
    <>
      <div className="page-head">
        <p className="sub">
          Registered services and their dependency relationships (FR-17). Select a
          service to trace what it relies on and what relies on it.
        </p>
        {selectedId && (
          <button className="btn ghost sm" onClick={() => setSelectedId(null)}>
            Clear selection
          </button>
        )}
      </div>

      {loadError && <div className="alert">{loadError}</div>}

      {graph && graph.cycles.length > 0 && (
        <div className="alert" role="status">
          {graph.cycles.length} dependency cycle
          {graph.cycles.length > 1 ? "s" : ""} detected:{" "}
          {graph.cycles
            .map((c) => c.map((id) => nameById.get(id) ?? id).join(" ↔ "))
            .join("; ")}
          . Cycles complicate root-cause and blast-radius reasoning.
        </div>
      )}

      {!hasGraph ? (
        <section className="panel">
          <h2>No services yet</h2>
          <p className="muted">
            Register services and map their dependencies on the{" "}
            <a className="link" href="/services">
              Services
            </a>{" "}
            screen; they will appear here.
          </p>
        </section>
      ) : (
        <section className="panel">
          <div className="legend" aria-hidden="true">
            <span className="kind fact">● relies on this (blast radius)</span>
            <span className="kind hypothesis">● this relies on (upstream)</span>
            <span className="kind recommendation">● selected</span>
            <span className="kind note" style={{ color: "var(--danger)" }}>● incident / anomaly</span>
          </div>

          <svg
            className="svc-map"
            viewBox={`0 0 ${VIEW_W} ${VIEW_H}`}
            role="img"
            aria-label="Service dependency graph"
          >
            <defs>
              <marker
                id="arrow"
                viewBox="0 0 10 10"
                refX="9"
                refY="5"
                markerWidth="7"
                markerHeight="7"
                orient="auto-start-reverse"
              >
                <path d="M 0 0 L 10 5 L 0 10 z" className="svc-arrow" />
              </marker>
            </defs>

            {/* Edges first so nodes draw on top. */}
            {graph!.edges.map((e, i) => {
              const a = positions.get(e.source_service_id);
              const b = positions.get(e.target_service_id);
              if (!a || !b) return null;
              // Shorten the segment so the arrowhead lands on the node border.
              const dx = b.x - a.x;
              const dy = b.y - a.y;
              const len = Math.hypot(dx, dy) || 1;
              const ux = dx / len;
              const uy = dy / len;
              const x1 = a.x + ux * NODE_R;
              const y1 = a.y + uy * NODE_R;
              const x2 = b.x - ux * (NODE_R + 6);
              const y2 = b.y - uy * (NODE_R + 6);
              const active =
                lineage.has(e.source_service_id) && lineage.has(e.target_service_id);
              return (
                <line
                  key={i}
                  x1={x1}
                  y1={y1}
                  x2={x2}
                  y2={y2}
                  className={active ? "svc-edge active" : "svc-edge"}
                  markerEnd="url(#arrow)"
                />
              );
            })}

            {/* Nodes. */}
            {graph!.nodes.map((node) => {
              const p = positions.get(node.id)!;
              return (
                <g
                  key={node.id}
                  className={nodeClass(node.id, node.name)}
                  transform={`translate(${p.x},${p.y})`}
                  role="button"
                  tabIndex={0}
                  aria-label={`${node.name} (${node.environment})`}
                  onClick={() =>
                    setSelectedId((cur) => (cur === node.id ? null : node.id))
                  }
                  onKeyDown={(ev) => {
                    if (ev.key === "Enter" || ev.key === " ") {
                      ev.preventDefault();
                      setSelectedId((cur) => (cur === node.id ? null : node.id));
                    }
                  }}
                >
                  <circle r={NODE_R} />
                  <text className="svc-label" textAnchor="middle" dy="-2">
                    {shorten(node.name)}
                  </text>
                  <text className="svc-sublabel" textAnchor="middle" dy="12">
                    {shorten(node.environment, 10)}
                  </text>
                </g>
              );
            })}
          </svg>

          {selectedId && hood && <NeighborhoodDetail hood={hood} nameById={nameById} />}
        </section>
      )}
    </>
  );
}

function NeighborhoodDetail({
  hood,
  nameById,
}: {
  hood: ServiceNeighborhood;
  nameById: Map<string, string>;
}) {
  const selfName = nameById.get(hood.service_id) ?? "service";
  return (
    <div className="hood">
      <div className="hood-col">
        <h3>
          <span className="kind hypothesis">relies on</span> {selfName}
        </h3>
        {hood.direct_dependencies.length === 0 ? (
          <p className="muted">No direct dependencies.</p>
        ) : (
          <ul className="hood-list">
            {hood.direct_dependencies.map((d) => (
              <li key={d.id}>
                {nameById.get(d.id) ?? d.name}{" "}
                {d.dependency_type && <span className="pill sm">{d.dependency_type}</span>}
              </li>
            ))}
          </ul>
        )}
        {hood.transitive_dependencies.length > hood.direct_dependencies.length && (
          <p className="muted sm">
            {hood.transitive_dependencies.length} total upstream (incl. indirect).
          </p>
        )}
      </div>

      <div className="hood-col">
        <h3>
          <span className="kind fact">relied on by</span> {selfName}
        </h3>
        {hood.direct_dependents.length === 0 ? (
          <p className="muted">No service depends on this one.</p>
        ) : (
          <ul className="hood-list">
            {hood.direct_dependents.map((d) => (
              <li key={d.id}>
                {nameById.get(d.id) ?? d.name}{" "}
                {d.dependency_type && <span className="pill sm">{d.dependency_type}</span>}
              </li>
            ))}
          </ul>
        )}
        {hood.transitive_dependents.length > hood.direct_dependents.length && (
          <p className="muted sm">
            {hood.transitive_dependents.length} total downstream (blast radius, incl.
            indirect).
          </p>
        )}
      </div>
    </div>
  );
}

export default function ServiceMapPage() {
  return (
    <AppShell>
      <ServiceMapContent />
    </AppShell>
  );
}
