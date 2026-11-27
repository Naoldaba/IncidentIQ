"use client";

// Sign in / register screen (SRS §10, FR-01). A single screen toggles between
// signing into an existing account and registering a new workspace. On success
// the user is redirected to the dashboard.

import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";

import { ApiError } from "../../lib/api";
import { useAuth } from "../../lib/auth";

type Mode = "signin" | "register";

export default function SignInPage() {
  const { user, loading, signIn, signUp } = useAuth();
  const router = useRouter();

  const [mode, setMode] = useState<Mode>("signin");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [workspaceName, setWorkspaceName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // Already signed in → leave the auth screen.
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
        await signUp(email.trim(), password, name.trim(), workspaceName.trim());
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
      <div className="auth-card">
        <div className="brand">
          <h1>IncidentIQ</h1>
        </div>
        <p className="sub">
          {mode === "signin"
            ? "Sign in to your workspace."
            : "Create a workspace to get started."}
        </p>

        <form onSubmit={onSubmit} className="form">
          {mode === "register" && (
            <>
              <label className="field">
                <span>Your name</span>
                <input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  required
                  autoComplete="name"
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
            </>
          )}
          <label className="field">
            <span>Email</span>
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
              autoComplete="email"
            />
          </label>
          <label className="field">
            <span>Password</span>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              minLength={mode === "register" ? 8 : undefined}
              autoComplete={mode === "signin" ? "current-password" : "new-password"}
            />
            {mode === "register" && (
              <span className="hint">At least 8 characters.</span>
            )}
          </label>

          {error && <div className="alert">{error}</div>}

          <button className="btn primary" type="submit" disabled={submitting}>
            {submitting
              ? "Please wait…"
              : mode === "signin"
                ? "Sign in"
                : "Create workspace"}
          </button>
        </form>

        <p className="muted switch">
          {mode === "signin" ? (
            <>
              No account?{" "}
              <button
                className="linkbtn"
                onClick={() => {
                  setMode("register");
                  setError(null);
                }}
              >
                Register a workspace
              </button>
            </>
          ) : (
            <>
              Already have an account?{" "}
              <button
                className="linkbtn"
                onClick={() => {
                  setMode("signin");
                  setError(null);
                }}
              >
                Sign in
              </button>
            </>
          )}
        </p>
      </div>
    </main>
  );
}
