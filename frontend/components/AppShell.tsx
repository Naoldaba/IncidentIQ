"use client";

// Authenticated layout: top nav + sign-out, with a client-side auth guard.
// Pages that require a signed-in user render inside <AppShell>. While the
// session is being restored we show a neutral loading state; if there is no
// user we redirect to /signin.

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";

import { useAuth } from "../lib/auth";

const NAV = [
  { href: "/", label: "Dashboard" },
  { href: "/incidents", label: "Incidents" },
  { href: "/services", label: "Services" },
  { href: "/service-map", label: "Service map" },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const { user, loading, signOut } = useAuth();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (!loading && !user) router.replace("/signin");
  }, [loading, user, router]);

  if (loading) {
    return (
      <main className="shell">
        <p className="muted">Loading…</p>
      </main>
    );
  }
  if (!user) return null; // redirecting

  return (
    <div>
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand">
            <span className="brand-name">IncidentIQ</span>
            <nav className="nav">
              {NAV.map((item) => {
                const active =
                  item.href === "/"
                    ? pathname === "/"
                    : pathname === item.href || pathname.startsWith(`${item.href}/`);
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    className={active ? "nav-link active" : "nav-link"}
                  >
                    {item.label}
                  </Link>
                );
              })}
            </nav>
          </div>
          <div className="account">
            <span className="muted">{user.email}</span>
            <button className="btn ghost" onClick={signOut}>
              Sign out
            </button>
          </div>
        </div>
      </header>
      <main className="shell">{children}</main>
    </div>
  );
}
