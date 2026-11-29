"use client";

// Authenticated layout. A dark navigation rail on the left, a sticky top bar
// (breadcrumb + page title + notification/user controls), and the page content
// column. A client-side auth guard redirects to /signin when there is no session.

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { ReactElement, useCallback, useEffect, useState } from "react";

import { API_BASE, Incident, apiFetch } from "../lib/api";
import { useAuth } from "../lib/auth";
import {
  AlertIcon,
  AnalyticsIcon,
  AnomalyIcon,
  AuditIcon,
  BellIcon,
  FeedbackIcon,
  IncidentsIcon,
  IntegrationsIcon,
  InvestigationsIcon,
  KnowledgeIcon,
  NotificationsIcon,
  OverviewIcon,
  ReportsIcon,
  SearchIcon,
  ServicesIcon,
} from "./icons";

type NavEntry = {
  href: string;
  label: string;
  icon: (p: { size?: number; className?: string }) => ReactElement;
  badgeKey?: "open" | "investigating";
};

const OPERATIONS: NavEntry[] = [
  { href: "/", label: "Overview", icon: OverviewIcon },
  { href: "/incidents", label: "Incidents", icon: IncidentsIcon, badgeKey: "open" },
  { href: "/services", label: "Services", icon: ServicesIcon },
  {
    href: "/investigations",
    label: "Investigations",
    icon: InvestigationsIcon,
    badgeKey: "investigating",
  },
];

const INTELLIGENCE: NavEntry[] = [
  { href: "/knowledge-base", label: "Knowledge Base", icon: KnowledgeIcon },
  { href: "/reports", label: "Reports", icon: ReportsIcon },
  { href: "/analytics", label: "Analytics", icon: AnalyticsIcon },
  { href: "/anomalies", label: "Anomalies", icon: AnomalyIcon },
  { href: "/notifications", label: "Notifications", icon: NotificationsIcon },
  { href: "/feedback", label: "Feedback", icon: FeedbackIcon },
];

const AUDIT: NavEntry[] = [
  { href: "/audit", label: "Audit Trail", icon: AuditIcon },
];

const SETTINGS: NavEntry[] = [
  { href: "/settings/integrations", label: "Integrations", icon: IntegrationsIcon },
];

// Route → top-bar breadcrumb section + title. Detail routes fall back to a
// generic title; the specific entity name is shown in the page content.
function routeMeta(pathname: string): { section: string; title: string } {
  if (pathname === "/") return { section: "Overview", title: "Operations Overview" };
  if (pathname.startsWith("/incidents/"))
    return { section: "Incidents", title: "Incident detail" };
  if (pathname.startsWith("/incidents"))
    return { section: "Incidents", title: "Incidents" };
  if (pathname.startsWith("/service-map"))
    return { section: "Services", title: "Service map" };
  if (pathname.startsWith("/services"))
    return { section: "Services", title: "Services" };
  if (pathname.startsWith("/investigations/"))
    return { section: "Investigations", title: "Investigation trace" };
  if (pathname.startsWith("/investigations"))
    return { section: "Investigations", title: "Investigations" };
  if (pathname.startsWith("/knowledge-base"))
    return { section: "Knowledge Base", title: "Knowledge Base" };
  if (pathname.startsWith("/reports"))
    return { section: "Reports", title: "Reports" };
  if (pathname.startsWith("/notifications"))
    return { section: "Notifications", title: "Notifications" };
  if (pathname.startsWith("/analytics"))
    return { section: "Analytics", title: "Reliability Analytics" };
  if (pathname.startsWith("/anomalies"))
    return { section: "Anomalies", title: "Anomaly Detection" };
  if (pathname.startsWith("/alerts"))
    return { section: "Alerts", title: "Alert Signals" };
  if (pathname.startsWith("/feedback"))
    return { section: "Feedback", title: "Feedback & Resolution" };
  if (pathname.startsWith("/audit"))
    return { section: "Audit", title: "Audit Trail" };
  if (pathname.startsWith("/settings/integrations"))
    return { section: "Settings", title: "Integration Settings" };
  if (pathname.startsWith("/profile"))
    return { section: "Profile", title: "Profile Settings" };
  return { section: "Overview", title: "Operations Overview" };
}

function isActive(pathname: string, href: string): boolean {
  if (href === "/") return pathname === "/";
  return pathname === href || pathname.startsWith(`${href}/`);
}

function initials(name: string | undefined): string {
  if (!name) return "··";
  const parts = name.trim().split(/\s+/);
  const first = parts[0]?.[0] ?? "";
  const last = parts.length > 1 ? parts[parts.length - 1][0] : "";
  return (first + last).toUpperCase() || "··";
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const { user, token, loading, signOut } = useAuth();
  const router = useRouter();
  const pathname = usePathname();

  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(() => {
    try { return localStorage.getItem("incidentiq.sidebar") === "collapsed"; } catch { return false; }
  });
  const [counts, setCounts] = useState<{ open: number; investigating: number } | null>(
    null,
  );

  const closeSidebar = useCallback(() => setSidebarOpen(false), []);

  const toggleCollapsed = useCallback(() => {
    setCollapsed((prev) => {
      const next = !prev;
      try { localStorage.setItem("incidentiq.sidebar", next ? "collapsed" : "expanded"); } catch {}
      return next;
    });
  }, []);

  // Close sidebar on route change.
  useEffect(() => {
    setSidebarOpen(false);
  }, [pathname]);

  // Mark incidents as viewed when visiting the incidents page.
  useEffect(() => {
    if (pathname?.startsWith("/incidents")) {
      try { localStorage.setItem("incidentiq.incidents_viewed_at", new Date().toISOString()); } catch {}
    }
  }, [pathname]);

  useEffect(() => {
    if (!loading && !user) router.replace("/signin");
  }, [loading, user, router]);

  useEffect(() => {
    if (!token) return;
    apiFetch<Incident[]>("/api/incidents", { token })
      .then((list) => {
        let lastViewed: string | null = null;
        try { lastViewed = localStorage.getItem("incidentiq.incidents_viewed_at"); } catch {}
        const unseen = lastViewed
          ? list.filter((i) => i.status !== "Resolved" && i.status !== "Closed" && i.created_at > lastViewed).length
          : list.filter((i) => i.status !== "Resolved" && i.status !== "Closed").length;
        const investigating = list.filter((i) =>
          ["Triaging", "Investigating", "Mitigating"].includes(i.status),
        ).length;
        setCounts({ open: unseen, investigating });
      })
      .catch(() => setCounts(null));
  }, [token, pathname]);

  if (loading) {
    return (
      <div className="layout">
        <main className="shell">
          <p className="muted">Loading…</p>
        </main>
      </div>
    );
  }
  if (!user) return null; // redirecting

  const meta = routeMeta(pathname);

  function badgeFor(entry: NavEntry): { value: number; alert: boolean } | null {
    if (!entry.badgeKey || !counts) return null;
    const value = counts[entry.badgeKey];
    if (value === 0) return null;
    return { value, alert: entry.badgeKey === "open" };
  }

  function renderNav(entries: NavEntry[]) {
    return entries.map((entry) => {
      const active = isActive(pathname, entry.href);
      const Icon = entry.icon;
      const badge = badgeFor(entry);
      return (
        <Link
          key={entry.href}
          href={entry.href}
          className={active ? "nav-item active" : "nav-item"}
          aria-current={active ? "page" : undefined}
        >
          <Icon size={18} />
          <span className="nav-label">{entry.label}</span>
          {badge && (
            <span className={badge.alert ? "nav-badge alert" : "nav-badge"}>
              {badge.value}
            </span>
          )}
        </Link>
      );
    });
  }

  return (
    <div className="layout">
      {sidebarOpen && (
        <div className="sidebar-overlay" onClick={closeSidebar} aria-hidden />
      )}
      <aside className={`sidebar${sidebarOpen ? " open" : ""}${collapsed ? " collapsed" : ""}`}>
        <div className="sidebar-brand">
          <span
            className="logo-badge"
            role={collapsed ? "button" : undefined}
            tabIndex={collapsed ? 0 : undefined}
            aria-label={collapsed ? "Expand sidebar" : undefined}
            onClick={collapsed ? toggleCollapsed : undefined}
            style={collapsed ? { cursor: "pointer" } : undefined}
          >
            <SearchIcon size={16} />
          </span>
          <span className="brand-name">IncidentIQ</span>
          <button
            className="collapse-btn"
            onClick={toggleCollapsed}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            <svg width={14} height={14} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round">
              {collapsed
                ? <polyline points="9 18 15 12 9 6" />
                : <polyline points="15 18 9 12 15 6" />
              }
            </svg>
          </button>
          <button
            className="sidebar-close"
            onClick={closeSidebar}
            aria-label="Close navigation"
          >
            <svg width={18} height={18} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round">
              <line x1="18" y1="6" x2="6" y2="18" />
              <line x1="6" y1="6" x2="18" y2="18" />
            </svg>
          </button>
        </div>

        <nav className="sidebar-nav" aria-label="Primary">
          <div className="nav-section">
            <div className="nav-section-label">Operations</div>
            {renderNav(OPERATIONS)}
          </div>
          <div className="nav-section">
            <div className="nav-section-label">Intelligence</div>
            {renderNav(INTELLIGENCE)}
          </div>
          <div className="nav-section">
            <div className="nav-section-label">Audit</div>
            {renderNav(AUDIT)}
          </div>
          <div className="nav-section">
            <div className="nav-section-label">Settings</div>
            {renderNav(SETTINGS)}
          </div>
        </nav>

        <div className="sidebar-footer">
          <button className="nav-item" onClick={signOut} style={{ width: "100%", marginBottom: 12 }}>
            <svg width={18} height={18} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round">
              <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
              <polyline points="16 17 21 12 16 7" />
              <line x1="21" y1="12" x2="9" y2="12" />
            </svg>
            <span className="nav-label">Sign out</span>
          </button>
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <button
            className="hamburger"
            onClick={() => setSidebarOpen((v) => !v)}
            aria-label="Toggle navigation"
          >
            <svg width={20} height={20} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round">
              <line x1="3" y1="6" x2="21" y2="6" />
              <line x1="3" y1="12" x2="21" y2="12" />
              <line x1="3" y1="18" x2="21" y2="18" />
            </svg>
          </button>
          <div>
            <div className="breadcrumb">
              <Link href="/">IncidentIQ</Link> &nbsp;/&nbsp; {meta.section}
            </div>
            <h1>{meta.title}</h1>
          </div>
          <div className="topbar-actions">
            <Link href="/notifications" className="icon-btn" aria-label="Notifications">
              <BellIcon size={18} />
              <span className="ping" />
            </Link>
            <Link href="/profile" className="user-chip" style={{ textDecoration: "none", color: "inherit" }}>
              {user.avatar_url ? (
                <img
                  src={user.avatar_url.startsWith("http") ? user.avatar_url : `${API_BASE}${user.avatar_url}`}
                  alt={user.name}
                  style={{
                    width: 32,
                    height: 32,
                    borderRadius: "50%",
                    objectFit: "cover",
                    flexShrink: 0,
                  }}
                />
              ) : (
                <span className="avatar">{initials(user.name)}</span>
              )}
              <div>
                <div className="user-name">{user.name}</div>
                <div className="user-role">{user.job_title || user.role}</div>
              </div>
            </Link>
          </div>
        </header>

        <div className="content">{children}</div>
      </div>
    </div>
  );
}
