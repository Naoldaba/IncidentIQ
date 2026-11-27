"use client";

// Notification settings & history screen (SRS §10, FR-33/42/43). Lists
// notification delivery records, shows delivery status, and provides retry
// controls. In-app display of investigation progress, approval requests,
// and action outcomes (FR-33).

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { ApiError, NotificationRecord, apiFetch } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { AppShell } from "../../components/AppShell";

function fmt(ts: string | null): string {
  if (!ts) return "—";
  try {
    return new Date(ts).toLocaleString();
  } catch {
    return ts;
  }
}

function ChannelPill({ channel }: { channel: string }) {
  const cls =
    channel === "slack"
      ? "pill sev-low"
      : channel === "email"
        ? "pill sev-medium"
        : "pill sm";
  return <span className={cls}>{channel}</span>;
}

function StatusPill({ status }: { status: string }) {
  const cls =
    status === "delivered"
      ? "pill sev-low"
      : status === "failed"
        ? "pill sev-critical"
        : status === "sent"
          ? "pill sev-medium"
          : "pill sm";
  return <span className={cls}>{status}</span>;
}

function NotificationsContent() {
  const { token } = useAuth();
  const [records, setRecords] = useState<NotificationRecord[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [filterChannel, setFilterChannel] = useState("");
  const [filterStatus, setFilterStatus] = useState("");
  const [retrying, setRetrying] = useState<string | null>(null);

  const reload = useCallback(async () => {
    if (!token) return;
    try {
      const params = new URLSearchParams();
      if (filterChannel) params.set("channel", filterChannel);
      if (filterStatus) params.set("delivery_status", filterStatus);
      const qs = params.toString() ? `?${params}` : "";
      const data = await apiFetch<NotificationRecord[]>(
        `/api/notifications${qs}`,
        { token },
      );
      setRecords(data);
      setError(null);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to load notifications.",
      );
    }
  }, [token, filterChannel, filterStatus]);

  useEffect(() => {
    reload();
  }, [reload]);

  async function handleRetry(id: string) {
    if (!token) return;
    setRetrying(id);
    try {
      await apiFetch(`/api/notifications/${id}/retry`, {
        method: "POST",
        token,
      });
      await reload();
    } catch {
      // ignore — user will see the row status
    } finally {
      setRetrying(null);
    }
  }

  return (
    <div>
      {/* Filters */}
      <div className="panel" style={{ marginBottom: 16 }}>
        <div className="panel-head">
          <strong>Filters</strong>
        </div>
        <div style={{ display: "flex", gap: 12, padding: "8px 16px 12px" }}>
          <select
            value={filterChannel}
            onChange={(e) => setFilterChannel(e.target.value)}
            style={{ padding: "4px 8px", borderRadius: 6, border: "1px solid var(--border)" }}
          >
            <option value="">All channels</option>
            <option value="slack">Slack</option>
            <option value="email">Email</option>
            <option value="in_app">In-app</option>
          </select>
          <select
            value={filterStatus}
            onChange={(e) => setFilterStatus(e.target.value)}
            style={{ padding: "4px 8px", borderRadius: 6, border: "1px solid var(--border)" }}
          >
            <option value="">All statuses</option>
            <option value="pending">Pending</option>
            <option value="sent">Sent</option>
            <option value="delivered">Delivered</option>
            <option value="failed">Failed</option>
          </select>
          <button className="pill sev-low" onClick={reload}>
            Refresh
          </button>
        </div>
      </div>

      {error && <p style={{ color: "var(--danger)" }}>{error}</p>}

      {/* Notification list */}
      <div className="panel">
        <div className="panel-head">
          <strong>Notification history</strong>
          <span className="muted" style={{ marginLeft: 8 }}>
            {records.length} records
          </span>
        </div>
        <table className="table">
          <thead>
            <tr>
              <th>Channel</th>
              <th>Kind</th>
              <th>Recipient</th>
              <th>Status</th>
              <th>Retries</th>
              <th>Sent</th>
              <th>Created</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {records.length === 0 && (
              <tr>
                <td colSpan={8} className="muted" style={{ textAlign: "center" }}>
                  No notifications yet.
                </td>
              </tr>
            )}
            {records.map((n) => (
              <tr key={n.id}>
                <td>
                  <ChannelPill channel={n.channel} />
                </td>
                <td>{n.kind.replace(/_/g, " ")}</td>
                <td style={{ maxWidth: 200, overflow: "hidden", textOverflow: "ellipsis" }}>
                  {n.recipient}
                </td>
                <td>
                  <StatusPill status={n.delivery_status} />
                </td>
                <td>
                  {n.retry_count}/{n.max_retries}
                </td>
                <td>{fmt(n.sent_at)}</td>
                <td>{fmt(n.created_at)}</td>
                <td>
                  {(n.delivery_status === "pending" || n.delivery_status === "failed") && (
                    <button
                      className="pill sm"
                      onClick={() => handleRetry(n.id)}
                      disabled={retrying === n.id}
                    >
                      {retrying === n.id ? "…" : "Retry"}
                    </button>
                  )}
                  {n.incident_id && (
                    <Link
                      href={`/incidents/${n.incident_id}`}
                      className="pill sm"
                      style={{ marginLeft: 4 }}
                    >
                      View incident
                    </Link>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default function NotificationsPage() {
  return (
    <AppShell>
      <NotificationsContent />
    </AppShell>
  );
}
