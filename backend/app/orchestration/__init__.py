"""Investigation orchestration subsystem (SRS §6, Phase 3).

A centrally orchestrated multi-agent design: the ``Investigation Orchestrator``
plans a run, delegates bounded tasks to specialist agents, and the deterministic
backend retains authority over state, budgets, tool authorization, persistence,
and audit (SRS §6.1). Agents perform **analytical tasks only** — they never hold
secrets, write to the database, or execute arbitrary actions (§6.7, §12).

Module map:
  - ``states``   — investigation & task state-machine helpers (§6.5).
  - ``budgets``  — per-investigation execution budgets + enforcement (FR-13).
  - ``context``  — scoped shared investigation context (FR-12).
  - ``policy``   — backend tool-authorization layer (§6.7).
  - ``audit``    — append-only audit recording (FR-34, NFR-17).
  - ``agents``   — agent interface, versioned schemas, registry, stub Triage.
  - ``orchestrator`` — create/plan/finalize an investigation run (FR-09, §6.4).
  - ``queue``    — atomic DB-backed task claim (NFR-14).
  - ``runner``   — execute one task: validate, run, persist, retry, audit.
  - ``engine``   — the worker's single-step driver over queued work.
"""

from __future__ import annotations
