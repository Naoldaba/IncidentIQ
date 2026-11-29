"use client";

// Sign in / register screen. Split layout: branding panel on the left,
// auth form on the right. On success the user is redirected to the dashboard.

import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";

import { ApiError } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { EyeIcon, EyeOffIcon, SearchIcon } from "../../components/icons";

type Mode = "signin" | "register";

function PipelineIcon({ d }: { d: string }) {
  return (
    <svg
      width={20}
      height={20}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.8}
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d={d} />
    </svg>
  );
}

export default function SignInPage() {
  const { user, loading, signIn, signUp } = useAuth();
  const router = useRouter();

  const [mode, setMode] = useState<Mode>("signin");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [workspaceName, setWorkspaceName] = useState("");
  const [jobTitle, setJobTitle] = useState("");
  const [customJobTitle, setCustomJobTitle] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [showPassword, setShowPassword] = useState(false);

  useEffect(() => {
    if (!loading && user) router.replace("/");
  }, [loading, user, router]);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      if (mode === "signin") {
        await signIn(email.trim(), password);
      } else {
        const finalTitle = jobTitle === "Other" ? customJobTitle.trim() : jobTitle;
        await signUp(email.trim(), password, name.trim(), workspaceName.trim(), finalTitle || undefined);
      }
      router.replace("/");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="auth-shell">
      {/* Left branding panel */}
      <div className="auth-left">
        <div className="auth-brand">
          <span className="logo-badge">
            <SearchIcon size={18} />
          </span>
          <div>
            <div className="auth-brand-name">IncidentIQ</div>
            <div className="auth-brand-sub">Ops Intelligence</div>
          </div>
        </div>

        <div className="auth-hero">
          <h2>
            Autonomous Incident
            <br />
            Intelligence Platform
          </h2>
          <p>
            A multi-agent platform for incident correlation, evidence-based
            investigation, change impact analysis, and coordinated response.
          </p>

          <div className="auth-pipeline">
            <div className="auth-pipeline-head">
              <span className="auth-pipeline-label">Agent Pipeline</span>
              <span className="pill ok" style={{ fontSize: "0.68rem" }}>Active</span>
            </div>
            <div className="auth-pipeline-steps">
              <div className="auth-pipeline-step">
                <PipelineIcon d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83" />
                <span>Correlate</span>
              </div>
              <div className="auth-pipeline-step">
                <PipelineIcon d="M12 8v4l3 2M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20Z" />
                <span>Investigate</span>
              </div>
              <div className="auth-pipeline-step">
                <PipelineIcon d="M9 12l2 2 4-4M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20Z" />
                <span>Resolve</span>
              </div>
            </div>
          </div>
        </div>

        <div className="auth-version">v2.0 · Enterprise</div>
      </div>

      {/* Right auth form */}
      <div className="auth-right">
        <div className="auth-card">
          <h1>
            {mode === "signin"
              ? "Sign in to IncidentIQ"
              : "Create your workspace"}
          </h1>
          <div className="tag">
            {mode === "signin"
              ? "Access your organization's incident command workspace"
              : "Set up a new workspace for your team"}
          </div>

          <form onSubmit={onSubmit} className="form" style={{ marginTop: 0 }}>
            {mode === "register" && (
              <>
                <label className="field">
                  <span>Your name</span>
                  <input
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    required
                    autoComplete="name"
                    placeholder="Elena Rostova"
                  />
                </label>
                <label className="field">
                  <span>Workspace name</span>
                  <input
                    value={workspaceName}
                    onChange={(e) => setWorkspaceName(e.target.value)}
                    required
                    placeholder="Acme SRE"
                  />
                </label>
                <label className="field">
                  <span>Your role</span>
                  <select
                    value={jobTitle}
                    onChange={(e) => {
                      setJobTitle(e.target.value);
                      if (e.target.value !== "Other") setCustomJobTitle("");
                    }}
                    style={{ width: "100%" }}
                  >
                    <option value="">— select your role —</option>
                    <option value="Site Reliability Engineer">Site Reliability Engineer</option>
                    <option value="Software Engineer">Software Engineer</option>
                    <option value="DevOps Engineer">DevOps Engineer</option>
                    <option value="Engineering Manager">Engineering Manager</option>
                    <option value="Platform Engineer">Platform Engineer</option>
                    <option value="Security Engineer">Security Engineer</option>
                    <option value="Other">Other</option>
                  </select>
                </label>
                {jobTitle === "Other" && (
                  <label className="field">
                    <span>Specify your role</span>
                    <input
                      value={customJobTitle}
                      onChange={(e) => setCustomJobTitle(e.target.value)}
                      placeholder="e.g. Data Engineer"
                      maxLength={100}
                    />
                  </label>
                )}
              </>
            )}
            <label className="field">
              <span>Work email</span>
              <input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
                autoComplete="email"
                placeholder="you@company.com"
              />
            </label>
            <label className="field">
              <span>Password</span>
              <div style={{ position: "relative" }}>
                <input
                  type={showPassword ? "text" : "password"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                  minLength={mode === "register" ? 8 : undefined}
                  autoComplete={mode === "signin" ? "current-password" : "new-password"}
                  placeholder="Enter your password"
                  style={{ width: "100%", paddingRight: 40 }}
                />
                <button
                  type="button"
                  onClick={() => setShowPassword(!showPassword)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  style={{
                    position: "absolute",
                    right: 8,
                    top: "50%",
                    transform: "translateY(-50%)",
                    background: "none",
                    border: "none",
                    color: "var(--muted)",
                    cursor: "pointer",
                    padding: 4,
                    display: "flex",
                    alignItems: "center",
                  }}
                >
                  {showPassword ? <EyeOffIcon size={16} /> : <EyeIcon size={16} />}
                </button>
              </div>
              {mode === "register" && (
                <span className="hint">At least 8 characters.</span>
              )}
            </label>

            {mode === "signin" && (
              <div style={{ textAlign: "right", marginTop: -4, marginBottom: 4 }}>
                <a
                  href="/forgot-password"
                  style={{ fontSize: "0.82rem", color: "var(--accent)" }}
                >
                  Forgot password?
                </a>
              </div>
            )}

            {error && <div className="alert">{error}</div>}

            <button
              className="btn primary"
              type="submit"
              disabled={submitting}
              style={{
                width: "100%",
                padding: "12px 16px",
                fontSize: "0.95rem",
                borderRadius: 8,
                marginTop: 4,
              }}
            >
              {submitting
                ? "Please wait…"
                : mode === "signin"
                  ? "Sign In to Workspace"
                  : "Create Workspace"}
            </button>

            <button
              type="button"
              className="btn"
              onClick={() => {
                setMode(mode === "signin" ? "register" : "signin");
                setError(null);
              }}
              style={{
                width: "100%",
                padding: "12px 16px",
                fontSize: "0.95rem",
                borderRadius: 8,
              }}
            >
              {mode === "signin" ? "Create an Account" : "Sign in instead"}
            </button>
          </form>
        </div>
      </div>
    </main>
  );
}
