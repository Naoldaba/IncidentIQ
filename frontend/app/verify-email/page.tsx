"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { ApiError, apiFetch } from "../../lib/api";
import { SearchIcon } from "../../components/icons";

type Status = "verifying" | "success" | "error";

function VerifyContent() {
  const params = useSearchParams();
  const token = params.get("token") ?? "";

  const [status, setStatus] = useState<Status>("verifying");
  const [error, setError] = useState("");

  useEffect(() => {
    if (!token) {
      setStatus("error");
      setError("Missing verification token.");
      return;
    }

    let cancelled = false;
    (async () => {
      try {
        await apiFetch("/api/auth/verify-email", {
          method: "POST",
          body: { token },
        });
        if (!cancelled) setStatus("success");
      } catch (err) {
        if (!cancelled) {
          setStatus("error");
          setError(
            err instanceof ApiError
              ? err.message
              : "Verification failed.",
          );
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [token]);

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

          {status === "verifying" && (
            <>
              <h1>Verifying your email</h1>
              <p className="tag" style={{ lineHeight: 1.5 }}>
                Please wait…
              </p>
            </>
          )}

          {status === "success" && (
            <>
              <h1>Email verified</h1>
              <p
                className="tag"
                style={{ lineHeight: 1.5, marginBottom: 16 }}
              >
                Your email has been verified successfully.
              </p>
              <Link
                href="/"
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
                Go to Dashboard
              </Link>
            </>
          )}

          {status === "error" && (
            <>
              <h1>Verification failed</h1>
              <div className="alert" style={{ marginBottom: 16 }}>
                {error}
              </div>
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
          )}
        </div>
      </div>
    </main>
  );
}

export default function VerifyEmailPage() {
  return (
    <Suspense>
      <VerifyContent />
    </Suspense>
  );
}
