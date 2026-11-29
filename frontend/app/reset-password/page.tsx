"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { FormEvent, Suspense, useState } from "react";

import { ApiError, apiFetch } from "../../lib/api";
import { EyeIcon, EyeOffIcon, SearchIcon } from "../../components/icons";

function ResetForm() {
  const params = useSearchParams();
  const token = params.get("token") ?? "";

  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (password !== confirm) {
      setError("Passwords do not match.");
      return;
    }
    if (!token) {
      setError("Missing reset token. Please use the link from your email.");
      return;
    }
    setSubmitting(true);
    try {
      await apiFetch("/api/auth/reset-password", {
        method: "POST",
        body: { token, new_password: password },
      });
      setDone(true);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Something went wrong.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="auth-shell" style={{ gridTemplateColumns: "1fr" }}>
      <div className="auth-right">
        <div className="auth-card">
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 10,
              marginBottom: 20,
            }}
          >
            <span
              className="logo-badge"
              style={{ width: 32, height: 32, fontSize: "0.8rem" }}
            >
              <SearchIcon size={16} />
            </span>
            <span style={{ fontWeight: 600, fontSize: "1.05rem" }}>
              IncidentIQ
            </span>
          </div>

          {done ? (
            <>
              <h1>Password reset</h1>
              <p
                className="tag"
                style={{ lineHeight: 1.5, marginBottom: 16 }}
              >
                Your password has been updated successfully.
              </p>
              <Link
                href="/signin"
                className="btn primary"
                style={{
                  display: "block",
                  textAlign: "center",
                  width: "100%",
                  padding: "12px 16px",
                  fontSize: "0.95rem",
                  borderRadius: 8,
                }}
              >
                Sign In
              </Link>
            </>
          ) : (
            <>
              <h1>Set a new password</h1>
              <p
                className="tag"
                style={{ lineHeight: 1.5, marginBottom: 16 }}
              >
                Enter your new password below.
              </p>

              <form onSubmit={onSubmit} className="form" style={{ marginTop: 0 }}>
                <label className="field">
                  <span>New password</span>
                  <div style={{ position: "relative" }}>
                    <input
                      type={showPassword ? "text" : "password"}
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      required
                      minLength={8}
                      autoComplete="new-password"
                      placeholder="Enter new password"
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
                      {showPassword ? (
                        <EyeOffIcon size={16} />
                      ) : (
                        <EyeIcon size={16} />
                      )}
                    </button>
                  </div>
                  <span className="hint">At least 8 characters.</span>
                </label>

                <label className="field">
                  <span>Confirm password</span>
                  <input
                    type="password"
                    value={confirm}
                    onChange={(e) => setConfirm(e.target.value)}
                    required
                    minLength={8}
                    autoComplete="new-password"
                    placeholder="Re-enter new password"
                  />
                </label>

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
                  {submitting ? "Resetting…" : "Reset Password"}
                </button>
              </form>
            </>
          )}
        </div>
      </div>
    </main>
  );
}

export default function ResetPasswordPage() {
  return (
    <Suspense>
      <ResetForm />
    </Suspense>
  );
}
