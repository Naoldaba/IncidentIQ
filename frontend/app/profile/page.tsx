"use client";

import { FormEvent, useEffect, useState } from "react";

import { ApiError, AuthUser, apiFetch } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { AppShell } from "../../components/AppShell";
import { LockIcon, UserIcon } from "../../components/icons";

function initials(name: string | undefined): string {
  if (!name) return "··";
  const parts = name.trim().split(/\s+/);
  const first = parts[0]?.[0] ?? "";
  const last = parts.length > 1 ? parts[parts.length - 1][0] : "";
  return (first + last).toUpperCase() || "··";
}

function ProfileContent() {
  const { user, token } = useAuth();

  const [name, setName] = useState(user?.name ?? "");
  const [nameMsg, setNameMsg] = useState<{ text: string; ok: boolean } | null>(null);
  const [nameBusy, setNameBusy] = useState(false);

  const [curPassword, setCurPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [pwMsg, setPwMsg] = useState<{ text: string; ok: boolean } | null>(null);
  const [pwBusy, setPwBusy] = useState(false);

  useEffect(() => {
    if (user) setName(user.name);
  }, [user]);

  async function handleNameSave(e: FormEvent) {
    e.preventDefault();
    if (!token || !name.trim()) return;
    setNameBusy(true);
    setNameMsg(null);
    try {
      await apiFetch<AuthUser>("/api/auth/me", {
        method: "PATCH",
        token,
        body: { name: name.trim() },
      });
      setNameMsg({ text: "Name updated.", ok: true });
    } catch (err) {
      setNameMsg({
        text: err instanceof ApiError ? err.message : "Failed to update name.",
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
      setPwMsg({ text: "Password changed.", ok: true });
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

  return (
    <>
      {/* Profile header */}
      <section className="panel" style={{ display: "flex", alignItems: "center", gap: 20 }}>
        <div className="avatar" style={{ width: 64, height: 64, fontSize: "1.4rem" }}>
          {initials(user.name)}
        </div>
        <div>
          <div style={{ fontSize: "1.2rem", fontWeight: 700 }}>{user.name}</div>
          <div className="muted">{user.email}</div>
          <span className="pill sm" style={{ marginTop: 4 }}>{user.role}</span>
        </div>
      </section>

      {/* Edit name */}
      <section className="panel">
        <div className="panel-head">
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <UserIcon size={18} />
            <h2 style={{ margin: 0 }}>Profile Information</h2>
          </div>
        </div>
        <form onSubmit={handleNameSave} className="form" style={{ maxWidth: 480 }}>
          <label className="field">
            <span>Email</span>
            <input type="email" value={user.email} disabled />
          </label>
          <label className="field">
            <span>Name</span>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
              minLength={1}
              maxLength={200}
            />
          </label>
          <label className="field">
            <span>Role</span>
            <input type="text" value={user.role} disabled />
          </label>
          {nameMsg && (
            <div style={{ color: nameMsg.ok ? "var(--ok)" : "var(--danger)", fontSize: "0.85rem" }}>
              {nameMsg.text}
            </div>
          )}
          <button className="btn primary" type="submit" disabled={nameBusy || !name.trim()}>
            {nameBusy ? "Saving…" : "Save changes"}
          </button>
        </form>
      </section>

      {/* Change password */}
      <section className="panel">
        <div className="panel-head">
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <LockIcon size={18} />
            <h2 style={{ margin: 0 }}>Change Password</h2>
          </div>
        </div>
        <form onSubmit={handlePasswordChange} className="form" style={{ maxWidth: 480 }}>
          <label className="field">
            <span>Current password</span>
            <input
              type="password"
              value={curPassword}
              onChange={(e) => setCurPassword(e.target.value)}
              required
              autoComplete="current-password"
            />
          </label>
          <label className="field">
            <span>New password</span>
            <input
              type="password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              required
              minLength={8}
              autoComplete="new-password"
            />
            <span className="hint">At least 8 characters.</span>
          </label>
          <label className="field">
            <span>Confirm new password</span>
            <input
              type="password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              required
              minLength={8}
              autoComplete="new-password"
            />
          </label>
          {pwMsg && (
            <div style={{ color: pwMsg.ok ? "var(--ok)" : "var(--danger)", fontSize: "0.85rem" }}>
              {pwMsg.text}
            </div>
          )}
          <button
            className="btn primary"
            type="submit"
            disabled={pwBusy || !curPassword || !newPassword || !confirmPassword}
          >
            {pwBusy ? "Changing…" : "Change password"}
          </button>
        </form>
      </section>

      {/* Account info */}
      <section className="panel">
        <div className="panel-head">
          <h2>Account Details</h2>
        </div>
        <div className="row">
          <span className="muted">User ID</span>
          <span className="mono" style={{ fontSize: "0.82rem" }}>{user.id}</span>
        </div>
        <div className="row">
          <span className="muted">Workspace ID</span>
          <span className="mono" style={{ fontSize: "0.82rem" }}>{user.workspace_id}</span>
        </div>
        <div className="row">
          <span className="muted">Member since</span>
          <span>{new Date(user.created_at).toLocaleDateString()}</span>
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
