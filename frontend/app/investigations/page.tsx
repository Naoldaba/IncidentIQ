"use client";

// Investigations index (SRS §10). Placeholder until the investigations listing
// endpoint lands; the per-run trace already exists at /investigations/[id].
// Rendered inside the shared AppShell so the design stays consistent.

import Link from "next/link";

import { AppShell } from "../../components/AppShell";

export default function InvestigationsPage() {
  return (
    <AppShell>
      <section className="panel">
        <h2>Investigations</h2>
        <p className="muted">
          Investigation runs are launched from an incident. Open an incident and
          follow its investigation trace to see agent delegation, evidence, and
          budgets. A cross-incident investigation listing arrives in a later phase.
        </p>
        <p style={{ marginTop: 12 }}>
          <Link href="/incidents" className="btn sm">
            Go to Incidents
          </Link>
        </p>
      </section>
    </AppShell>
  );
}
