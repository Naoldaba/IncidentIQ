"use client";

// Risk & Priority panel (SRS §10, §4.7, FR-39/40, NFR-15).
// Shows the current risk score, P1–P4 priority, factor breakdown with
// contributions, unknown inputs, config version, and an authorized override
// control. Fetched from GET /api/incidents/{id}/risk.

import { useCallback, useEffect, useState } from "react";

import {
  ApiError,
  FACTOR_LABELS,
  PRIORITY_LABELS,
  RiskAssessment,
  apiFetch,
} from "../lib/api";
import { useAuth } from "../lib/auth";

function scoreColor(score: number): string {
  if (score >= 85) return "var(--sev-critical)";
  if (score >= 65) return "#d9480f";
  if (score >= 40) return "var(--warn)";
  return "var(--sev-low)";
}

function priClass(priority: string): string {
  return `pill pri-${priority.toLowerCase()}`;
}

export function RiskPanel({ incidentId }: { incidentId: string }) {
  const { token } = useAuth();
  const [risk, setRisk] = useState<RiskAssessment | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showOverride, setShowOverride] = useState(false);
  const [overridePri, setOverridePri] = useState("P1");
  const [overrideReason, setOverrideReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!token) return;
    try {
      const data = await apiFetch<RiskAssessment>(
        `/api/incidents/${incidentId}/risk`,
        { token },
      );
      setRisk(data);
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setRisk(null);
        setError(null);
      } else {
        setError(
          err instanceof ApiError ? err.message : "Failed to load risk.",
        );
      }
    }
  }, [token, incidentId]);

  useEffect(() => {
    load();
  }, [load]);

  async function triggerCalculation() {
    if (!token) return;
    setBusy(true);
    setActionError(null);
    try {
      const data = await apiFetch<RiskAssessment>(
        `/api/incidents/${incidentId}/risk/calculate`,
        { method: "POST", token },
      );
      setRisk(data);
    } catch (err) {
      setActionError(
        err instanceof ApiError ? err.message : "Calculation failed.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function submitOverride() {
    if (!token || !overrideReason.trim()) return;
    setBusy(true);
    setActionError(null);
    try {
      const data = await apiFetch<RiskAssessment>(
        `/api/incidents/${incidentId}/risk/override`,
        {
          method: "POST",
          token,
          body: { priority: overridePri, rationale: overrideReason.trim() },
        },
      );
      setRisk(data);
      setShowOverride(false);
      setOverrideReason("");
    } catch (err) {
      setActionError(
        err instanceof ApiError ? err.message : "Override failed.",
      );
    } finally {
      setBusy(false);
    }
  }

  if (error) {
    return (
      <section className="panel">
        <h2>Risk & Priority</h2>
        <div className="alert">{error}</div>
      </section>
    );
  }

  if (!risk) {
    return (
      <section className="panel">
        <h2>Risk & Priority</h2>
        <p className="muted sm">
          No risk assessment yet.
        </p>
        <button
          className="btn sm"
          disabled={busy}
          onClick={triggerCalculation}
        >
          Calculate Risk
        </button>
        {actionError && (
          <div className="alert" style={{ marginTop: 8 }}>
            {actionError}
          </div>
        )}
      </section>
    );
  }

  const color = scoreColor(risk.score);

  return (
    <section className="panel">
      <div className="panel-head">
        <div>
          <h2>Risk & Priority</h2>
          <div className="panel-sub">
            Deterministic score from weighted impact factors (FR-39)
          </div>
        </div>
        <div style={{ display: "flex", gap: 6 }}>
          <button
            className="btn sm"
            disabled={busy}
            onClick={triggerCalculation}
            aria-label="Recalculate risk"
          >
            Recalculate
          </button>
          <button
            className="btn sm"
            disabled={busy}
            onClick={() => setShowOverride(!showOverride)}
            aria-label="Override priority"
          >
            Override
          </button>
        </div>
      </div>

      {risk.is_override && risk.override_priority && (
        <div className="risk-override-banner" role="status">
          Priority overridden to {risk.override_priority} (
          {PRIORITY_LABELS[risk.override_priority] ?? risk.override_priority})
          {risk.override_rationale && ` — ${risk.override_rationale}`}
        </div>
      )}

      {actionError && (
        <div className="alert" style={{ marginBottom: 10 }}>
          {actionError}
        </div>
      )}

      <div className="risk-score">
        <div className="score-num" style={{ color }}>
          {risk.score}
        </div>
        <div>
          <span className={priClass(risk.effective_priority)}>
            {risk.effective_priority}{" "}
            {PRIORITY_LABELS[risk.effective_priority] ?? ""}
          </span>
          <div className="score-label">
            out of <strong>100</strong>
          </div>
        </div>
      </div>

      <div className="risk-bar" aria-label={`Risk score ${risk.score} out of 100`}>
        <div
          className="risk-bar-fill"
          style={{ width: `${risk.score}%`, background: color }}
        />
      </div>

      {/* Factor breakdown */}
      <div
        className="factor-row"
        style={{ fontWeight: 700, fontSize: "0.72rem", color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.04em" }}
      >
        <span>Factor</span>
        <span style={{ textAlign: "right" }}>Weight</span>
        <span>Value</span>
        <span style={{ textAlign: "right" }}>Contrib.</span>
      </div>
      {risk.factors.map((f) => (
        <div key={f.name} className="factor-row">
          <span className={`factor-name${f.is_unknown ? " unknown" : ""}`}>
            {FACTOR_LABELS[f.name] ?? f.name}
            {f.is_unknown && " (unknown)"}
          </span>
          <span className="factor-weight">{f.weight_percent}%</span>
          <span className="factor-bar-cell">
            <div className="factor-bar-bg">
              <div
                className="factor-bar-fg"
                style={{
                  width: f.is_unknown ? "0%" : `${f.normalized_value ?? 0}%`,
                  background: f.is_unknown ? "var(--muted)" : "var(--accent)",
                }}
              />
            </div>
          </span>
          <span className="factor-contrib">
            {f.is_unknown ? "—" : f.contribution.toFixed(1)}
          </span>
        </div>
      ))}

      {risk.unknown_factors.length > 0 && (
        <p className="muted sm" style={{ marginTop: 10 }}>
          Missing: {risk.unknown_factors.map((f) => FACTOR_LABELS[f] ?? f).join(", ")}
          {" "}— handled with &ldquo;{risk.missing_data_policy}&rdquo; policy.
        </p>
      )}

      <div className="risk-meta">
        <span>Config v{risk.config_version}</span>
        <span>Assessed {new Date(risk.created_at).toLocaleString()}</span>
      </div>

      {/* Override form */}
      {showOverride && (
        <div style={{ marginTop: 14, padding: "12px 0 0", borderTop: "1px solid var(--border)" }}>
          <div className="form">
            <label className="field">
              <span>New priority</span>
              <select
                value={overridePri}
                onChange={(e) => setOverridePri(e.target.value)}
              >
                <option value="P1">P1 — Critical</option>
                <option value="P2">P2 — High</option>
                <option value="P3">P3 — Medium</option>
                <option value="P4">P4 — Low</option>
              </select>
            </label>
            <label className="field">
              <span>Rationale (required, FR-40)</span>
              <input
                type="text"
                placeholder="Why is the computed priority incorrect?"
                value={overrideReason}
                onChange={(e) => setOverrideReason(e.target.value)}
                maxLength={1000}
              />
            </label>
            <button
              className="btn primary sm"
              disabled={busy || !overrideReason.trim()}
              onClick={submitOverride}
            >
              Apply Override
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
