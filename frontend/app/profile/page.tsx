"use client";

// Profile management page. Two-column layout: avatar/identity on the left,
// personal info and password forms on the right.

import { FormEvent, useEffect, useRef, useState } from "react";

import { ApiError, AuthUser, apiFetch } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { useProfilePicture } from "../../lib/useProfilePicture";
import { AppShell } from "../../components/AppShell";
import { EyeIcon, EyeOffIcon } from "../../components/icons";

function initials(name: string | undefined): string {
  if (!name) return "··";
  const parts = name.trim().split(/\s+/);
  const first = parts[0]?.[0] ?? "";
  const last = parts.length > 1 ? parts[parts.length - 1][0] : "";
  return (first + last).toUpperCase() || "··";
}

function PasswordInput({
  value,
  onChange,
  placeholder,
  autoComplete,
}: {
  value: string;
  onChange: (v: string) => void;
  placeholder: string;
  autoComplete: string;
}) {
  const [show, setShow] = useState(false);
  return (
    <div style={{ position: "relative" }}>
      <input
        type={show ? "text" : "password"}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        required
        minLength={8}
        autoComplete={autoComplete}
        placeholder={placeholder}
        style={{ width: "100%", paddingRight: 40 }}
      />
      <button
        type="button"
        onClick={() => setShow(!show)}
        aria-label={show ? "Hide password" : "Show password"}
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
        {show ? <EyeOffIcon size={16} /> : <EyeIcon size={16} />}
      </button>
    </div>
  );
}

function ProfileContent() {
  const { user, token, refreshUser } = useAuth();
  const { picture, uploading, upload, remove } = useProfilePicture(user?.avatar_url ?? null, token);
  const fileRef = useRef<HTMLInputElement>(null);
  const [picError, setPicError] = useState<string | null>(null);

  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [jobTitle, setJobTitle] = useState("");
  const [customJobTitle, setCustomJobTitle] = useState("");
  const [nameMsg, setNameMsg] = useState<{ text: string; ok: boolean } | null>(null);
  const [nameBusy, setNameBusy] = useState(false);

  const [curPassword, setCurPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [pwMsg, setPwMsg] = useState<{ text: string; ok: boolean } | null>(null);
  const [pwBusy, setPwBusy] = useState(false);
  const [verifyMsg, setVerifyMsg] = useState<string | null>(null);
  const [verifyBusy, setVerifyBusy] = useState(false);

  const JOB_TITLE_OPTIONS = [
    "Site Reliability Engineer",
    "Software Engineer",
    "DevOps Engineer",
    "Engineering Manager",
    "Platform Engineer",
    "Security Engineer",
  ];

  useEffect(() => {
    if (user) {
      const parts = user.name.trim().split(/\s+/);
      setFirstName(parts[0] ?? "");
      setLastName(parts.slice(1).join(" "));
      const title = user.job_title ?? "";
      if (!title || JOB_TITLE_OPTIONS.includes(title)) {
        setJobTitle(title);
        setCustomJobTitle("");
      } else {
        setJobTitle("Other");
        setCustomJobTitle(title);
      }
    }
  }, [user]);

  async function handleNameSave(e: FormEvent) {
    e.preventDefault();
    if (!token || !firstName.trim()) return;
    const fullName = [firstName.trim(), lastName.trim()].filter(Boolean).join(" ");
    const finalTitle = jobTitle === "Other" ? customJobTitle.trim() : jobTitle;
    setNameBusy(true);
    setNameMsg(null);
    try {
      await apiFetch<AuthUser>("/api/auth/me", {
        method: "PATCH",
        token,
        body: { name: fullName, job_title: finalTitle || null },
      });
      await refreshUser();
      setNameMsg({ text: "Profile updated successfully.", ok: true });
    } catch (err) {
      setNameMsg({
        text: err instanceof ApiError ? err.message : "Failed to update profile.",
        ok: false,
      });
    } finally {
      setNameBusy(false);
    }
  }

  async function handlePasswordChange(e: FormEvent) {
    e.preventDefault();
    if (!token) return;
    setPwMsg(null);

    if (newPassword !== confirmPassword) {
      setPwMsg({ text: "New passwords do not match.", ok: false });
      return;
    }

    setPwBusy(true);
    try {
      await apiFetch("/api/auth/password", {
        method: "PUT",
        token,
        body: {
          current_password: curPassword,
          new_password: newPassword,
        },
      });
      setPwMsg({ text: "Password updated successfully.", ok: true });
      setCurPassword("");
      setNewPassword("");
      setConfirmPassword("");
    } catch (err) {
      setPwMsg({
        text: err instanceof ApiError ? err.message : "Failed to change password.",
        ok: false,
      });
    } finally {
      setPwBusy(false);
    }
  }

  if (!user) return null;

  const fullName = [firstName.trim(), lastName.trim()].filter(Boolean).join(" ") || user.name;

  async function resendVerification() {
    if (!token) return;
    setVerifyBusy(true);
    setVerifyMsg(null);
    try {
      await apiFetch("/api/auth/resend-verification", { method: "POST", token });
      setVerifyMsg("Verification email sent. Check your inbox.");
    } catch (err) {
      setVerifyMsg(err instanceof ApiError ? err.message : "Failed to send.");
    } finally {
      setVerifyBusy(false);
    }
  }

  return (
    <>
    {user && !user.email_verified && (
      <div
        style={{
          background: "var(--warn-weak)",
          border: "1px solid var(--warn)",
          borderRadius: 8,
          padding: "10px 16px",
          marginBottom: 16,
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 12,
          fontSize: "0.88rem",
        }}
      >
        <span>
          Your email is not verified.{" "}
          {verifyMsg && (
            <span style={{ color: "var(--muted)" }}>{verifyMsg}</span>
          )}
        </span>
        <button
          className="btn"
          onClick={resendVerification}
          disabled={verifyBusy}
          style={{ fontSize: "0.82rem", whiteSpace: "nowrap" }}
        >
          {verifyBusy ? "Sending…" : "Resend verification email"}
        </button>
      </div>
    )}
    <section className="panel" style={{ padding: 0, overflow: "hidden" }}>
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "280px 1fr",
          minHeight: 520,
        }}
      >
        {/* Left: avatar column */}
        <div
          style={{
            borderRight: "1px solid var(--border)",
            padding: "36px 28px",
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            gap: 6,
          }}
        >
          {/* Avatar */}
          <div style={{ position: "relative", marginBottom: 8 }}>
            {picture ? (
              <img
                src={picture}
                alt={fullName}
                style={{
                  width: 100,
                  height: 100,
                  borderRadius: "50%",
                  objectFit: "cover",
                  border: "3px solid var(--border)",
                }}
              />
            ) : (
              <div
                className="avatar"
                style={{
                  width: 100,
                  height: 100,
                  fontSize: "2rem",
                  borderRadius: "50%",
                }}
              >
                {initials(fullName)}
              </div>
            )}
            <span
              style={{
                position: "absolute",
                bottom: 4,
                right: 4,
                width: 14,
                height: 14,
                borderRadius: "50%",
                background: "var(--ok)",
                border: "3px solid var(--panel)",
              }}
            />
          </div>

          <div style={{ fontSize: "1.1rem", fontWeight: 700, color: "var(--text)", textAlign: "center" }}>
            {fullName}
          </div>
          <div style={{ fontSize: "0.84rem", color: "var(--muted)", textAlign: "center" }}>
            {user.job_title || user.role}
          </div>

          {/* Role pills */}
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", justifyContent: "center", marginTop: 6 }}>
            <span className="pill ok" style={{ fontSize: "0.68rem", textTransform: "uppercase", letterSpacing: "0.04em" }}>
              {user.role}
            </span>
            {user.job_title && (
              <span className="pill" style={{ fontSize: "0.68rem" }}>
                {user.job_title}
              </span>
            )}
          </div>

          {/* Photo upload */}
          <input
            ref={fileRef}
            type="file"
            accept="image/png,image/jpeg,image/webp"
            style={{ display: "none" }}
            onChange={async (e) => {
              const file = e.target.files?.[0];
              if (!file) return;
              setPicError(null);
              try {
                await upload(file);
                await refreshUser();
              } catch (err) {
                setPicError(err instanceof Error ? err.message : "Upload failed.");
              }
              e.target.value = "";
            }}
          />
          <button
            className="btn primary"
            onClick={() => fileRef.current?.click()}
            disabled={uploading}
            style={{ width: "100%", marginTop: 14, fontSize: "0.84rem" }}
          >
            {uploading ? "Uploading…" : "Upload New Photo"}
          </button>
          {picture && (
            <button
              className="btn"
              onClick={async () => { await remove(); await refreshUser(); }}
              disabled={uploading}
              style={{ width: "100%", fontSize: "0.84rem" }}
            >
              Remove Photo
            </button>
          )}
          <div style={{ fontSize: "0.72rem", color: "var(--muted)", textAlign: "center", marginTop: 4 }}>
            PNG, JPG, or WEBP up to 4 MB.
            {"\n"}Recommended 256×256px.
          </div>
          {picError && (
            <div style={{ color: "var(--danger)", fontSize: "0.78rem", textAlign: "center", marginTop: 4 }}>
              {picError}
            </div>
          )}

          {/* Account details */}
          <div style={{ marginTop: "auto", width: "100%", paddingTop: 20, borderTop: "1px solid var(--border)" }}>
            <div style={{ fontSize: "0.76rem", color: "var(--muted)", marginBottom: 6 }}>
              Account Details
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", padding: "5px 0", fontSize: "0.78rem" }}>
              <span style={{ color: "var(--muted)" }}>User ID</span>
              <span className="mono" style={{ fontSize: "0.72rem", color: "var(--text-2)" }}>{user.id.slice(0, 8)}</span>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", padding: "5px 0", fontSize: "0.78rem" }}>
              <span style={{ color: "var(--muted)" }}>Workspace</span>
              <span className="mono" style={{ fontSize: "0.72rem", color: "var(--text-2)" }}>{user.workspace_id.slice(0, 8)}</span>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", padding: "5px 0", fontSize: "0.78rem" }}>
              <span style={{ color: "var(--muted)" }}>Member since</span>
              <span style={{ color: "var(--text-2)" }}>{new Date(user.created_at).toLocaleDateString()}</span>
            </div>
          </div>
        </div>

        {/* Right: forms column */}
        <div style={{ padding: "32px 32px" }}>
          {/* Personal Information */}
          <div style={{ marginBottom: 36 }}>
            <h2 style={{ margin: "0 0 4px", fontSize: "1.1rem" }}>Personal Information</h2>
            <p style={{ color: "var(--muted)", fontSize: "0.84rem", margin: "0 0 20px" }}>
              Update your display name and incident responder details
            </p>

            <form onSubmit={handleNameSave}>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14, marginBottom: 14 }}>
                <label className="field">
                  <span>First name</span>
                  <input
                    type="text"
                    value={firstName}
                    onChange={(e) => setFirstName(e.target.value)}
                    required
                    placeholder="First name"
                  />
                </label>
                <label className="field">
                  <span>Last name</span>
                  <input
                    type="text"
                    value={lastName}
                    onChange={(e) => setLastName(e.target.value)}
                    placeholder="Last name"
                  />
                </label>
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14, marginBottom: 14 }}>
                <label className="field">
                  <span>Role / Title</span>
                  <select
                    value={jobTitle}
                    onChange={(e) => {
                      setJobTitle(e.target.value);
                      if (e.target.value !== "Other") setCustomJobTitle("");
                    }}
                    style={{ width: "100%" }}
                  >
                    <option value="">— select your role —</option>
                    {JOB_TITLE_OPTIONS.map((t) => (
                      <option key={t} value={t}>{t}</option>
                    ))}
                    <option value="Other">Other</option>
                  </select>
                </label>
                <label className="field">
                  <span>Work email</span>
                  <input type="email" value={user.email} disabled />
                </label>
              </div>
              {jobTitle === "Other" && (
                <div style={{ marginBottom: 14 }}>
                  <label className="field">
                    <span>Specify your role</span>
                    <input
                      value={customJobTitle}
                      onChange={(e) => setCustomJobTitle(e.target.value)}
                      placeholder="e.g. Data Engineer"
                      maxLength={100}
                    />
                  </label>
                </div>
              )}

              {nameMsg && (
                <div style={{ color: nameMsg.ok ? "var(--ok)" : "var(--danger)", fontSize: "0.84rem", marginBottom: 10 }}>
                  {nameMsg.text}
                </div>
              )}

              <div style={{ display: "flex", justifyContent: "flex-end" }}>
                <button className="btn primary" type="submit" disabled={nameBusy || !firstName.trim()}>
                  {nameBusy ? "Saving…" : "Save Profile Changes"}
                </button>
              </div>
            </form>
          </div>

          {/* Password & Security */}
          <div style={{ borderTop: "1px solid var(--border)", paddingTop: 28 }}>
            <h2 style={{ margin: "0 0 4px", fontSize: "1.1rem" }}>Password & Security</h2>
            <p style={{ color: "var(--muted)", fontSize: "0.84rem", margin: "0 0 20px" }}>
              Update your account password to keep workspace access secure
            </p>

            <form onSubmit={handlePasswordChange}>
              <div style={{ marginBottom: 14 }}>
                <label className="field">
                  <span>Current password</span>
                  <PasswordInput
                    value={curPassword}
                    onChange={setCurPassword}
                    placeholder="Enter current password"
                    autoComplete="current-password"
                  />
                </label>
              </div>

              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14, marginBottom: 8 }}>
                <label className="field">
                  <span>New password</span>
                  <PasswordInput
                    value={newPassword}
                    onChange={setNewPassword}
                    placeholder="Enter new password"
                    autoComplete="new-password"
                  />
                </label>
                <label className="field">
                  <span>Confirm new password</span>
                  <PasswordInput
                    value={confirmPassword}
                    onChange={setConfirmPassword}
                    placeholder="Re-enter new password"
                    autoComplete="new-password"
                  />
                </label>
              </div>

              <p style={{ color: "var(--muted)", fontSize: "0.78rem", margin: "0 0 14px" }}>
                Use at least 8 characters with a mix of uppercase letters, numbers, and symbols.
              </p>

              {pwMsg && (
                <div style={{ color: pwMsg.ok ? "var(--ok)" : "var(--danger)", fontSize: "0.84rem", marginBottom: 10 }}>
                  {pwMsg.text}
                </div>
              )}

              <div style={{ display: "flex", justifyContent: "flex-end" }}>
                <button
                  className="btn primary"
                  type="submit"
                  disabled={pwBusy || !curPassword || !newPassword || !confirmPassword}
                >
                  {pwBusy ? "Updating…" : "Update Password"}
                </button>
              </div>
            </form>
          </div>
        </div>
      </div>
    </section>
    </>
  );
}

export default function ProfilePage() {
  return (
    <AppShell>
      <ProfileContent />
    </AppShell>
  );
}
