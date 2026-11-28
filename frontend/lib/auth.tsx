"use client";

// Client-side authentication context.
//
// The session token is kept in localStorage so a page refresh stays signed in.
// This is appropriate for the local prototype; the token carries only ids and an
// expiry (no secrets). On load we validate the token by fetching /api/auth/me and
// sign out if it is rejected (expired/invalid).

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";

import { apiFetch, AuthUser, TokenResponse } from "./api";

const TOKEN_KEY = "incidentiq.token";

type AuthState = {
  token: string | null;
  user: AuthUser | null;
  loading: boolean;
  signIn: (email: string, password: string) => Promise<void>;
  signUp: (
    email: string,
    password: string,
    name: string,
    workspaceName: string,
    jobTitle?: string,
  ) => Promise<void>;
  signOut: () => void;
  refreshUser: () => Promise<void>;
};

const AuthContext = createContext<AuthState | null>(null);

function readToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

function writeToken(token: string | null) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage unavailable (private mode) — session is in-memory only */
  }
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<AuthUser | null>(null);
  const [loading, setLoading] = useState(true);

  // Restore a persisted session on first mount.
  useEffect(() => {
    const stored = readToken();
    if (!stored) {
      setLoading(false);
      return;
    }
    apiFetch<AuthUser>("/api/auth/me", { token: stored })
      .then((u) => {
        setToken(stored);
        setUser(u);
      })
      .catch(() => {
        writeToken(null);
      })
      .finally(() => setLoading(false));
  }, []);

  const applyToken = useCallback(async (newToken: string) => {
    const u = await apiFetch<AuthUser>("/api/auth/me", { token: newToken });
    writeToken(newToken);
    setToken(newToken);
    setUser(u);
  }, []);

  const signIn = useCallback(
    async (email: string, password: string) => {
      const res = await apiFetch<TokenResponse>("/api/auth/login", {
        method: "POST",
        body: { email, password },
      });
      await applyToken(res.access_token);
    },
    [applyToken],
  );

  const signUp = useCallback(
    async (
      email: string,
      password: string,
      name: string,
      workspaceName: string,
      jobTitle?: string,
    ) => {
      const body: Record<string, string> = { email, password, name, workspace_name: workspaceName };
      if (jobTitle) body.job_title = jobTitle;
      const res = await apiFetch<TokenResponse>("/api/auth/register", {
        method: "POST",
        body,
      });
      await applyToken(res.access_token);
    },
    [applyToken],
  );

  const signOut = useCallback(() => {
    writeToken(null);
    setToken(null);
    setUser(null);
  }, []);

  const refreshUser = useCallback(async () => {
    if (!token) return;
    try {
      const u = await apiFetch<AuthUser>("/api/auth/me", { token });
      setUser(u);
    } catch {}
  }, [token]);

  const value = useMemo(
    () => ({ token, user, loading, signIn, signUp, signOut, refreshUser }),
    [token, user, loading, signIn, signUp, signOut, refreshUser],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within an AuthProvider");
  return ctx;
}
