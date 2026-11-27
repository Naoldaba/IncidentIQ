# IncidentIQ

Autonomous incident intelligence platform for small/medium SaaS teams. It ingests
monitoring events (primarily Sentry), groups them into incidents, and coordinates
specialized AI agents to investigate, retrieve code/historical context, assess
risk, and support **human-approved** follow-up actions.

> **Source of truth:** `docs/IncidentIQ_V-2.0.pdf` (SRS v2.0). The phased build
> plan is in [`IMPLEMENTATION.md`](IMPLEMENTATION.md). This repository is being
> built phase by phase. **Phases 1 (Foundation) and 2 (Event & incident core) are
> implemented.**

---

## What's implemented

**Phase 0 — local-first skeleton**

- **Frontend** (`frontend/`) — Next.js + TypeScript dashboard shell.
- **Backend** (`backend/`) — FastAPI **API** process and an **independently
  startable worker** process that share one codebase (SRS §7.4).
- **Database** — PostgreSQL (via Docker, `pgvector` image) — runs locally with no
  paid cloud service (AC-20, NFR-08).
- **Config** — server-side env loading + validation; secrets never reach the
  browser (NFR-01).
- **Fixtures** (`fixtures/`) — mock Sentry/GitHub payloads and a manual-event
  sample so the system is demonstrable without live providers (SRS §8.1).

**Phase 1 — Foundation** (FR-01, FR-02, FR-17, §12, AC-1)

- **Authentication** — register a workspace + owner, sign in, bounded session
  tokens (JWT); passwords stored only as bcrypt hashes (NFR-01).
- **Authorization** — every protected operation is scoped to the caller's
  workspace; cross-workspace access is denied (§12).
- **Schema + migrations** — Alembic migration for `workspaces`, `users`,
  `services`, `service_dependencies`, `integrations` (SRS §9.1). Integration
  credential references are stored **encrypted** server-side (§8.2).
- **Service catalog CRUD** — register/edit/delete monitored services with an
  optional repository mapping and criticality (FR-02).
- **Service dependency CRUD** — record directed dependency edges between services
  (FR-17; traversal + service map arrive in Phase 3.5).
- **UI** — sign-in screen, dashboard, and service settings screen (SRS §10).

**Phase 2 — Event & incident core** (FR-03–FR-08, FR-18, FR-37, §4.3, §9.2, AC-2/3/4)

- **Sentry webhook intake** — signature-authenticated endpoint that validates the
  HMAC-SHA256 signature, payload size, and JSON, then normalizes and persists the
  event (FR-03, FR-04, FR-18, §8.2). Invalid signatures and malformed payloads are
  rejected with useful errors (AC-3).
- **Manual event entry** — authenticated submission reusing the **same** intake
  pipeline as webhooks, so the system is demonstrable without a live provider
  (FR-03, §4.3, AC-2).
- **Normalization + durable persistence** — events are stored with timestamps,
  service, environment, source ids, error details, fingerprint, and trace id
  **before** any async dispatch (FR-05, NFR-02). The raw payload is stored
  separately with restricted access, and secret-looking values are redacted (§9.2).
- **Idempotency** — a repeated delivery (Sentry retry or re-posted manual event)
  maps onto the existing event via a unique `(workspace, dedup_key)` constraint —
  no duplicate events or downstream actions (FR-06, NFR-14, AC-4).
- **Incident grouping** — events sharing service + environment + fingerprint group
  into one non-terminal incident; a new signal opens a new incident (FR-07).
- **Lifecycle** — validated `New → Triaging → Investigating → Open → Mitigating →
  Resolved → Closed` transitions (FR-08).
- **UI** — incident list with search/filter by service, environment, status,
  severity, and text (FR-37); incident detail with events, affected service,
  status, timeline, lifecycle controls, and severity override (SRS §10).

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

# Create the schema (Phase 1 foundation + Phase 2 events/incidents):
alembic upgrade head
```

The migration reads `DATABASE_URL` from your `.env` (no credentials live in
`alembic.ini`). To create a new migration after changing a model:
`alembic revision --autogenerate -m "describe change"`.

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
│   │   ├── api/          # routers (auth, services, dependencies, webhooks, events, incidents)
│   │   ├── intake/       # signature verify, redaction, normalization, intake pipeline
│   │   ├── incidents/    # incident grouping + lifecycle transitions
│   │   ├── models/       # SQLAlchemy ORM (workspace, service, integration, event, incident)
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
│   ├── app/              # routes: / , /signin, /services, /incidents, /incidents/[id]
│   ├── components/       # AppShell (nav + auth guard)
│   └── lib/              # API client + auth context
├── fixtures/             # mock Sentry/GitHub payloads + manual event sample
├── docs/                 # SRS v2.0 (source of truth)
├── docker-compose.yml    # local PostgreSQL (pgvector image)
├── .env.example          # all server-side config (copy to .env)
└── IMPLEMENTATION.md      # phased roadmap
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

Phase 3 (Orchestration foundation): the `Investigation`/`AgentTask`/`Evidence`/
`AuditEvent` models, a DB-backed task queue consumed by the worker, the
investigation orchestrator and state machine with execution budgets, the agent
contract + tool policy layer, and the investigation trace UI. See
[`IMPLEMENTATION.md`](IMPLEMENTATION.md).
