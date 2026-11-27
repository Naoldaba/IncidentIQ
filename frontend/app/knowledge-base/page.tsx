"use client";

// Knowledge Base (SRS §7.2 knowledge service). Placeholder until semantic
// retrieval over approved resolved incidents/postmortems is wired (pgvector).
// Rendered inside the shared AppShell so the design stays consistent.

import { AppShell } from "../../components/AppShell";

export default function KnowledgeBasePage() {
  return (
    <AppShell>
      <section className="panel">
        <h2>Knowledge Base</h2>
        <p className="muted">
          Only approved resolved incidents and postmortems are indexed here, with
          semantic + metadata retrieval for similar historical incidents. This view
          arrives with the knowledge service and feedback loop in a later phase.
        </p>
      </section>
    </AppShell>
  );
}
