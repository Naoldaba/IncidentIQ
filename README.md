# IncidentIQ

Autonomous incident intelligence platform for small/medium SaaS teams. It ingests
monitoring events (primarily Sentry), groups them into incidents, and coordinates
specialized AI agents to investigate, retrieve code/historical context, assess
risk, and support **human-approved** follow-up actions.

> **Source of truth:** `docs/IncidentIQ_V-2.0.pdf` (SRS v2.0). The phased build
> plan is in [`IMPLEMENTATION.md`](IMPLEMENTATION.md). This repository is being
> built phase by phase. **Phases 1–7 are implemented** (Foundation through
> Response & Reporting).

---

## What's implemented

See [`IMPLEMENTATION.md`](IMPLEMENTATION.md) for the full phased roadmap. Current
state: **Phases 1–7 complete** — the platform handles the full vertical slice from
event intake through multi-agent investigation, risk assessment, remediation,
human-approved actions, and structured reporting.

### Key API endpoints

| Method | Path | Auth | Purpose |
|---|---|---|---|
| POST | `/api/auth/register` | — | Create workspace + owner, returns a token |
| POST | `/api/auth/login` | — | Exchange credentials for a token |
| GET | `/api/auth/me` | bearer | Current user |
| GET/POST | `/api/services` | bearer | List / create services |
| GET/PATCH/DELETE | `/api/services/{id}` | bearer | Read / update / delete a service |
| GET/POST | `/api/dependencies` | bearer | List / create dependency edges |
| DELETE | `/api/dependencies/{id}` | bearer | Delete a dependency edge |
| POST | `/api/webhooks/sentry/{workspace_id}` | signature | Sentry webhook intake (FR-03/18) |
| POST | `/api/events` | bearer | Submit a manual event (FR-03, §4.3) |
| GET | `/api/events/{id}` | bearer | Read a normalized event |
| GET | `/api/incidents` | bearer | List / filter incidents (FR-37) |
| GET | `/api/incidents/{id}` | bearer | Incident detail: events + timeline |
| PATCH | `/api/incidents/{id}/status` | bearer | Lifecycle transition (FR-08) |
| PATCH | `/api/incidents/{id}/severity` | bearer | Override severity (FR-15) |
| GET | `/api/incidents/{id}/investigations` | bearer | List investigation runs |
| GET | `/api/incidents/{id}/findings` | bearer | Latest findings (hypotheses, correlations, changes) |
| GET | `/api/incidents/{id}/report` | bearer | Investigation report / postmortem (FR-29) |
| GET/POST | `/api/incidents/{id}/notes` | bearer | List / add notes & corrections (FR-32) |
| GET | `/api/investigations/{id}` | bearer | Full investigation trace (tasks, evidence, findings) |
| GET | `/api/investigations/{id}/audit` | bearer | Audit trail for one run (FR-34) |
| GET | `/api/investigations/{id}/report` | bearer | Report for a specific run (FR-29) |
| GET | `/api/risk/{incident_id}` | bearer | Latest risk assessment (FR-39) |
| GET/POST | `/api/actions` | bearer | List / propose approval-controlled actions (FR-27) |
| POST | `/api/actions/{id}/approve` | bearer | Approve + execute an action (FR-27/28) |
| POST | `/api/actions/{id}/reject` | bearer | Reject a pending action (FR-27) |
| GET | `/api/actions/remediations/{incident_id}` | bearer | Remediation plans (FR-26) |
| GET/POST | `/api/knowledge` | bearer | Knowledge base records (FR-21) |

**Sentry webhook setup.** Each workspace points its Sentry integration at
`/api/webhooks/sentry/{workspace_id}` and sets `SENTRY_WEBHOOK_SECRET` so the
HMAC-SHA256 signature (`Sentry-Hook-Signature` header) is verified. With no secret
configured, the endpoint accepts **unsigned** payloads for local/mock demos
(SRS §8.1); configure the secret in any shared or production environment.

---

## Prerequisites

| Tool | Version used here | Notes |
|---|---|---|
| Node.js | 20+ (tested on 22) | frontend |
| Python | 3.11+ | backend |
| Docker + Compose v2 | any recent | local PostgreSQL |

No `psql` client is required — Postgres runs in Docker.

---

## Quick start

From the repository root:

### 1. Configure environment

```bash
cp .env.example .env
cp frontend/.env.local.example frontend/.env.local
```

The defaults in `.env` already point at the bundled Docker Postgres, so you can
run the whole stack **without editing anything**. Provider keys (Gemini, Sentry,
GitHub) are optional in Phase 0 — leave them blank to use mock fixtures.

### 2. Start PostgreSQL

```bash
docker compose up -d db
```

### 3. Install deps and apply database migrations (terminal 1)

```bash
cd backend
python -m venv .venv
# Windows:  .venv\Scripts\activate
# macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt

# Apply all database migrations (creates tables for all implemented phases):
alembic upgrade head
```

The migration reads `DATABASE_URL` from your `.env` (no credentials live in
`alembic.ini`). `alembic upgrade head` is **idempotent** — run it every time
you pull new changes to pick up any new migrations. Current migrations cover:

| Migration | Tables |
|---|---|
| `0001` | `workspaces`, `users`, `services`, `service_dependencies`, `integrations` |
| `0002` | `events`, `incidents` |
| `0003` | `investigations`, `agent_tasks`, `evidence`, `audit_events` |
| `0004` | `incident_relations`, `change_references`, `hypotheses` |
| `bf1f…` | `knowledge_records`, `risk_assessments`, `remediation_plans`, `action_logs`, `incident_notes` |

Other useful Alembic commands:

```bash
alembic current                              # show which migration the DB is at
alembic history                              # list all migrations
alembic downgrade -1                         # roll back one migration
alembic revision --autogenerate -m "describe change"  # generate a new migration after model changes
```

### 4. Start the backend API (same terminal)

```bash
uvicorn app.main:app --reload --port 8000
```

Check: <http://localhost:8000/health> → `{"status":"ok"}`, and
<http://localhost:8000/docs> for the API docs (now including auth, services, and
dependencies).

### 5. Start the worker (terminal 2) — *independent process*

```bash
cd backend
# activate the same .venv as above
python -m app.worker
```

The worker starts on its own, with no dependency on the API process (SRS §7.4).
It is currently a heartbeat loop that confirms database connectivity; the
DB-backed task queue and agents arrive in Phase 3.

### 6. Start the frontend (terminal 3)

```bash
cd frontend
npm install
npm run dev
```

Open <http://localhost:3000>. You'll be taken to the sign-in screen — register a
workspace, then add services and dependencies from the **Services** screen. On the
**Incidents** screen you can report an event manually (or send a Sentry webhook to
`/api/webhooks/sentry/{workspace_id}`) and watch it group into an incident with a
timeline and lifecycle controls.

### 7. (Optional) Run backend tests

```bash
cd backend
pip install -r requirements-dev.txt
pytest
```

### Troubleshooting: port 5432 already in use

If another PostgreSQL (a native install or another container) already occupies
port **5432**, change the host port in `.env` — set `POSTGRES_PORT` to a free
port and update the port in `DATABASE_URL` to match (both must agree), then
`docker compose up -d db`. For example, this project's local `.env` uses `5433`.

If the DB rejects the password after you change credentials, the Docker volume
was initialized with the old ones — reset it with `docker compose down -v`
(this deletes local DB data) and bring it back up.

---

## Provider & free-tier verification checklist (Phase 0, task 1)

The core demo **must not require a paid API plan or enabled cloud billing**
(SRS §8.1). Account verification is manual — complete this before wiring live
integrations. None of it blocks running the Phase 0 skeleton.

- [ ] **Google Gemini** — create an API key in Google AI Studio. Confirm the
      free tier is active and note its **rate limits / daily quotas**. Pick a
      model available on that tier and set `GEMINI_MODEL` (default:
      `gemini-2.5-flash`). Confirm no billing/payment method is required.
- [ ] **Sentry** — confirm a free/developer account can create a webhook
      integration and provides a **signing secret** (for `SENTRY_WEBHOOK_SECRET`,
      FR-18). Note event quotas.
- [ ] **GitHub** — create a token with **least-privilege, read-only** scopes
      (repo metadata, commits, PRs). Only add issue-write scope later when
      approval-gated issue creation is enabled (Phase 7). Confirm REST API rate
      limits for your account.
- [ ] Record each provider's quota/rate-limit so later phases can mark tasks as
      *waiting / rate-limited / failed* rather than discarding work (SRS §8.1).

When a provider is unavailable, keep using **manual event entry** and the
`fixtures/` payloads.

---

## Repository layout

```
.
├── backend/              # FastAPI API + worker (Python)
│   ├── app/
│   │   ├── api/          # routers (auth, services, events, incidents, investigations,
│   │   │                 #          actions, notes, reports, risk, knowledge, webhooks)
│   │   ├── intake/       # signature verify, redaction, normalization, intake pipeline
│   │   ├── incidents/    # incident grouping + lifecycle transitions
│   │   ├── integrations/ # GitHub REST client (live + fixture)
│   │   ├── models/       # SQLAlchemy ORM (all domain entities from SRS §9.1)
│   │   ├── orchestration/
│   │   │   ├── agents/   # 7 specialist agents + registry (triage, correlation,
│   │   │   │             #   repository, historical, rca, remediation, reporting)
│   │   │   ├── orchestrator.py  # investigation planning + dynamic delegation
│   │   │   └── runner.py        # task execution, schema validation, persistence
│   │   ├── response/     # approval workflow, action executor, GitHub issue creation
│   │   ├── risk/         # deterministic risk scoring engine
│   │   ├── schemas/      # Pydantic request/response contracts
│   │   ├── security/     # password hashing, JWT tokens, credential crypto
│   │   ├── config.py     # env loading + validation (secrets server-side)
│   │   ├── db.py         # PostgreSQL engine/session + health check
│   │   ├── main.py       # API process (uvicorn app.main:app)
│   │   └── worker.py     # worker process (python -m app.worker)
│   ├── migrations/       # Alembic migration environment + versions/
│   ├── tests/
│   ├── alembic.ini
│   ├── requirements.txt
│   └── requirements-dev.txt
├── frontend/             # Next.js + TypeScript dashboard
│   ├── app/              # routes: /, /signin, /services, /service-map, /incidents,
│   │                     #         /incidents/[id], /investigations/[id], /knowledge-base
│   ├── components/       # AppShell, findings, RiskPanel, response (action review,
│   │                     #   remediation, notes, report), icons
│   └── lib/              # API client + auth context
├── fixtures/             # mock Sentry/GitHub payloads + manual event sample
├── docs/                 # SRS v2.0 (source of truth)
├── docker-compose.yml    # local PostgreSQL (pgvector image)
├── .env.example          # all server-side config (copy to .env)
└── IMPLEMENTATION.md     # phased roadmap
```

---

## Security notes (enforced from Phase 0 onward)

- **Secrets stay server-side.** Only `NEXT_PUBLIC_*` values reach the browser;
  `/api/status` returns provider **booleans**, never key values (NFR-01, §8.2).
  Passwords are stored only as bcrypt hashes; integration credentials are stored
  encrypted (Fernet, keyed from `APP_SECRET`).
- **`APP_SECRET`** signs session tokens and derives the credential encryption
  key. It is optional for local dev (a public dev fallback is used, with a
  warning) but **required when `APP_ENV=production`** — set it to a random value:
  `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
- **Authorization is workspace-scoped.** Every protected endpoint only touches
  records in the caller's workspace (§12).
- **Never commit `.env`.** `.gitignore` excludes it; only `*.example` files are
  tracked. Do not commit real credentials (§9.2).
- The app runs **entirely locally** with no paid service (AC-20, NFR-08).

---

## Next

Phase 8 (Notifications, metrics/alert intake & feedback): Slack/email
notifications for incident updates and approval requests; provider-neutral
metrics/alert intake adapters; feedback loop that indexes approved outcomes
into the knowledge base. See [`IMPLEMENTATION.md`](IMPLEMENTATION.md).
