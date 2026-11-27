# IncidentIQ

Autonomous incident intelligence platform for small/medium SaaS teams. It ingests
monitoring events (primarily Sentry), groups them into incidents, and coordinates
specialized AI agents to investigate, retrieve code/historical context, assess
risk, and support **human-approved** follow-up actions.

> **Source of truth:** `docs/IncidentIQ_V-2.0.pdf` (SRS v2.0). The phased build
> plan is in [`IMPLEMENTATION.md`](IMPLEMENTATION.md). This repository is being
> built phase by phase. **You are looking at the Phase 0 skeleton.**

---

## What Phase 0 delivers

A runnable, local-first skeleton — no features yet, just the scaffold the rest of
the system plugs into:

- **Frontend** (`frontend/`) — Next.js + TypeScript dashboard shell that reports
  live API / database / integration status.
- **Backend** (`backend/`) — FastAPI **API** process and an **independently
  startable worker** process that share one codebase (SRS §7.4).
- **Database** — PostgreSQL (via Docker, using the `pgvector` image needed in
  later phases) — runs locally with no paid cloud service (AC-20, NFR-08).
- **Config** — server-side env loading + validation; secrets never reach the
  browser (NFR-01).
- **Fixtures** (`fixtures/`) — mock Sentry/GitHub payloads and a manual-event
  sample so the system is demonstrable without live providers (SRS §8.1).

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

### 3. Start the backend API (terminal 1)

```bash
cd backend
python -m venv .venv
# Windows:  .venv\Scripts\activate
# macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Check: <http://localhost:8000/health> → `{"status":"ok"}`, and
<http://localhost:8000/docs> for the API docs.

### 4. Start the worker (terminal 2) — *independent process*

```bash
cd backend
# activate the same .venv as above
python -m app.worker
```

The worker starts on its own, with no dependency on the API process (SRS §7.4).
In Phase 0 it is a heartbeat loop that confirms database connectivity; the
DB-backed task queue and agents arrive in Phase 3.

### 5. Start the frontend (terminal 3)

```bash
cd frontend
npm install
npm run dev
```

Open <http://localhost:3000>. The dashboard shell shows API, database, and
integration status.

### 6. (Optional) Run backend tests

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
│   │   ├── config.py     # env loading + validation (secrets server-side)
│   │   ├── db.py         # PostgreSQL engine/session + health check
│   │   ├── main.py       # API process (uvicorn app.main:app)
│   │   └── worker.py     # worker process (python -m app.worker)
│   ├── tests/
│   ├── requirements.txt
│   └── requirements-dev.txt
├── frontend/             # Next.js + TypeScript dashboard shell
│   └── app/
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
- **Never commit `.env`.** `.gitignore` excludes it; only `*.example` files are
  tracked. Do not commit real credentials (§9.2).
- The Phase 0 app runs **entirely locally** with no paid service (AC-20, NFR-08).

---

## Next

Phase 1 (Foundation): authentication, workspace/service model + migrations, and
the service settings UI. See [`IMPLEMENTATION.md`](IMPLEMENTATION.md).
