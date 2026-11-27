"use client";

// Reports / reliability analytics (SRS §10). Placeholder until reporting and
// reliability analytics are implemented. Rendered inside the shared AppShell so
// the design stays consistent.

import { AppShell } from "../../components/AppShell";

export default function ReportsPage() {
  return (
    <AppShell>
      <section className="panel">
        <h2>Reports</h2>
        <p className="muted">
          Incident reports, postmortem drafts, and reliability analytics (MTTD /
          MTTR trends, auto-investigation rate) will be surfaced here as those
          services land in later phases.
        </p>
      </section>
    </AppShell>
  );
}
