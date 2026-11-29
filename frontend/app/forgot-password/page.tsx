"use client";

import Link from "next/link";
import { FormEvent, useState } from "react";

import { ApiError, apiFetch } from "../../lib/api";
import { SearchIcon } from "../../components/icons";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await apiFetch("/api/auth/forgot-password", {
        method: "POST",
        body: { email: email.trim() },
      });
      setSent(true);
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
          <div style={{ marginBottom: 20 }}>
            <Link
              href="/signin"
              style={{ color: "var(--accent)", fontSize: "0.85rem" }}
            >
              &larr; Back to sign in
            </Link>
          </div>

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

          {sent ? (
            <>
              <h1>Check your email</h1>
              <p
                className="tag"
                style={{ lineHeight: 1.5, marginBottom: 16 }}
              >
                If <strong>{email}</strong> is registered, we sent a link to
                reset your password. The link expires in 30 minutes.
              </p>
              <p style={{ color: "var(--muted)", fontSize: "0.85rem" }}>
                Didn&apos;t receive it? Check your spam folder, or{" "}
                <button
                  type="button"
                  onClick={() => setSent(false)}
                  style={{
                    background: "none",
                    border: "none",
                    color: "var(--accent)",
                    cursor: "pointer",
                    padding: 0,
                    fontSize: "inherit",
                  }}
                >
                  try again
                </button>
                .
              </p>
            </>
          ) : (
            <>
              <h1>Reset your password</h1>
              <p
                className="tag"
                style={{ lineHeight: 1.5, marginBottom: 16 }}
              >
                Enter the email address associated with your account and
                we&apos;ll send you a link to reset your password.
              </p>

              <form onSubmit={onSubmit} className="form" style={{ marginTop: 0 }}>
                <label className="field">
                  <span>Email address</span>
                  <input
                    type="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    required
                    autoComplete="email"
                    placeholder="you@company.com"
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
                  {submitting ? "Sending…" : "Send Reset Link"}
                </button>
              </form>
            </>
          )}
        </div>
      </div>
    </main>
  );
}
