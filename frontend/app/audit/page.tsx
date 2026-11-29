"use client";

import { useEffect, useMemo, useState } from "react";
import { AuditEvent, apiFetch } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { AppShell } from "../../components/AppShell";
import { CpuIcon, FileIcon, UserCheckIcon, DocIcon } from "../../components/icons";

function ActorIcon({ kind }: { kind: string }) {
  switch (kind) {
    case "agent":
      return <CpuIcon size={16} />;
    case "report":
      return <DocIcon size={16} />;
    case "user":
      return <UserCheckIcon size={16} />;
    default:
      return <FileIcon size={16} />;
  }
}

function actorKind(evt: AuditEvent): "agent" | "user" | "report" | "log" {
  const ak = evt.actor_kind?.toLowerCase() ?? "";
  if (ak.includes("agent") || ak.includes("orchestrator")) return "agent";
  if (ak.includes("report")) return "report";
  if (ak.includes("user")) return "user";
  return "log";
}

export default function AuditPage() {
  const { token } = useAuth();
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState("");

  useEffect(() => {
    if (!token) return;
    apiFetch<AuditEvent[]>("/api/audit?limit=200", { token })
      .then(setEvents)
      .catch(() => setEvents([]))
      .finally(() => setLoading(false));
  }, [token]);

  const filtered = useMemo(() => {
    if (!filter) return events;
    const q = filter.toLowerCase();
    return events.filter(
      (e) =>
        (e.operation ?? "").toLowerCase().includes(q) ||
        (e.actor_label ?? "").toLowerCase().includes(q) ||
        (e.target_type ?? "").toLowerCase().includes(q) ||
        (e.message ?? "").toLowerCase().includes(q) ||
        (e.outcome ?? "").toLowerCase().includes(q)
    );
  }, [events, filter]);

  if (loading) return <AppShell><p className="muted">Loading audit trail…</p></AppShell>;

  return (
    <AppShell>
      <div style={{ display: "flex", gap: 12, marginBottom: 16, alignItems: "center" }}>
        <input
          placeholder="Filter by operation, actor, target…"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          style={{
            flex: 1,
            background: "var(--panel-2)",
            border: "1px solid var(--border-strong)",
            borderRadius: 8,
            color: "var(--text)",
            padding: "9px 12px",
            fontSize: "0.88rem",
            fontFamily: "inherit",
          }}
        />
        <span className="muted" style={{ fontSize: "0.8rem", whiteSpace: "nowrap" }}>
          {filtered.length} event{filtered.length !== 1 ? "s" : ""}
        </span>
      </div>

      {filtered.length === 0 ? (
        <section className="panel">
          <p className="muted" style={{ padding: 24, textAlign: "center" }}>
            {events.length === 0
              ? "No audit events recorded yet. Agent runs, user actions, and system operations will appear here."
              : "No events match your filter."}
          </p>
        </section>
      ) : (
        <section className="panel" style={{ overflow: "auto" }}>
          <table className="table" style={{ width: "100%" }}>
            <thead>
              <tr>
                <th style={{ width: 170 }}>Time</th>
                <th style={{ width: 36 }}></th>
                <th>Actor</th>
                <th>Operation</th>
                <th>Target</th>
                <th>Outcome</th>
                <th>Message</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((evt) => {
                const kind = actorKind(evt);
                return (
                  <tr key={evt.id}>
                    <td style={{ fontSize: "0.78rem", color: "var(--muted)", whiteSpace: "nowrap" }}>
                      {new Date(evt.created_at).toLocaleString()}
                    </td>
                    <td>
                      <span className={`activity-icon ${kind}`} style={{ width: 24, height: 24 }}>
                        <ActorIcon kind={kind} />
                      </span>
                    </td>
                    <td style={{ fontWeight: 600, fontSize: "0.85rem" }}>
                      {evt.actor_label ?? evt.actor_kind}
                    </td>
                    <td>
                      <span className="code-chip">{evt.operation}</span>
                    </td>
                    <td>
                      {evt.target_type && (
                        <span className="code-chip">{evt.target_type}</span>
                      )}
                    </td>
                    <td>
                      <span
                        className={`pill ${
                          evt.outcome === "success"
                            ? "ok"
                            : evt.outcome === "failure"
                              ? "sev-critical"
                              : "status-open"
                        }`}
                      >
                        {evt.outcome}
                      </span>
                    </td>
                    <td style={{ fontSize: "0.82rem", color: "var(--text-2)", maxWidth: 300, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      {evt.message ?? "—"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </section>
      )}
    </AppShell>
  );
}
