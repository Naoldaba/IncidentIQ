# IncidentIQ

Autonomous incident intelligence platform for small/medium SaaS teams. It ingests
monitoring events (primarily Sentry), groups them into incidents, and coordinates
specialized AI agents to investigate, retrieve code/historical context, assess
risk, and support **human-approved** follow-up actions.

---

## Prerequisites

| Tool | Version | Notes |
|---|---|---|
| Node.js | 20+ | frontend |
| Python | 3.11+ | backend |
| Docker + Compose v2 | any recent | local PostgreSQL |

---

## Quick start

### 1. Configure environment

```bash
cp .env.example .env
cp frontend/.env.local.example frontend/.env.local
```

The defaults already point at the bundled Docker Postgres — no editing needed.
Provider keys (Gemini, Sentry, GitHub) are optional; leave them blank to use
mock fixtures.

### 2. Start PostgreSQL

```bash
docker compose up -d db
```

### 3. Backend setup (terminal 1)

```bash
cd backend
python -m venv .venv
# Windows:  .venv\Scripts\activate
# macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
```

### 4. Start the API (same terminal)

```bash
uvicorn app.main:app --reload --port 8000
```

Verify: <http://localhost:8000/health> → `{"status":"ok"}`
API docs: <http://localhost:8000/docs>

### 5. Start the worker (terminal 2)

```bash
cd backend
# activate the same .venv
python -m app.worker
```

### 6. Start the frontend (terminal 3)

```bash
cd frontend
npm install
npm run dev
```

Open <http://localhost:3000>. Register a workspace, add services, then report
events manually or send Sentry webhooks to
`/api/webhooks/sentry/{workspace_id}`.

### 7. (Optional) Run tests

```bash
cd backend
pip install -r requirements-dev.txt
pytest
```

---

## Sentry webhook setup

Point your Sentry integration at `/api/webhooks/sentry/{workspace_id}` and set
`SENTRY_WEBHOOK_SECRET` in `.env` so HMAC-SHA256 signatures are verified. With
no secret configured, the endpoint accepts unsigned payloads for local demos.

---

## API endpoints

| Method | Path | Auth | Purpose |
|---|---|---|---|
| POST | `/api/auth/register` | — | Create workspace + owner |
| POST | `/api/auth/login` | — | Login, returns JWT |
| GET | `/api/auth/me` | bearer | Current user |
| GET/POST | `/api/services` | bearer | List / create services |
| GET/PATCH/DELETE | `/api/services/{id}` | bearer | Service CRUD |
| GET/POST | `/api/dependencies` | bearer | Service dependency edges |
| DELETE | `/api/dependencies/{id}` | bearer | Remove dependency |
| POST | `/api/webhooks/sentry/{workspace_id}` | signature | Sentry webhook intake |
| POST | `/api/events` | bearer | Manual event submission |
| GET | `/api/events/{id}` | bearer | Event detail |
| GET | `/api/incidents` | bearer | List / filter incidents |
| GET | `/api/incidents/{id}` | bearer | Incident detail + timeline |
| PATCH | `/api/incidents/{id}/status` | bearer | Lifecycle transition |
| PATCH | `/api/incidents/{id}/severity` | bearer | Override severity |
| GET | `/api/incidents/{id}/investigations` | bearer | Investigation runs |
| GET | `/api/incidents/{id}/findings` | bearer | Hypotheses, correlations, changes |
| GET | `/api/incidents/{id}/report` | bearer | Investigation report / postmortem |
| GET/POST | `/api/incidents/{id}/notes` | bearer | Notes & corrections |
| GET | `/api/investigations/{id}` | bearer | Full investigation trace |
| GET | `/api/investigations/{id}/audit` | bearer | Audit trail |
| GET | `/api/investigations/{id}/report` | bearer | Run-specific report |
| GET | `/api/risk/{incident_id}` | bearer | Risk assessment |
| GET/POST | `/api/actions` | bearer | List / propose actions |
| POST | `/api/actions/{id}/approve` | bearer | Approve + execute |
| POST | `/api/actions/{id}/reject` | bearer | Reject action |
| GET | `/api/actions/remediations/{incident_id}` | bearer | Remediation plans |
| GET/POST | `/api/knowledge` | bearer | Knowledge base records |

---

## Provider setup (optional)

The platform runs fully locally without any paid services. To connect live
providers:

- **Google Gemini** — create an API key in Google AI Studio (free tier). Set
  `GEMINI_API_KEY` and `GEMINI_MODEL` in `.env`.
- **Sentry** — create a webhook integration and set `SENTRY_WEBHOOK_SECRET`.
- **GitHub** — create a personal access token with read-only scopes (repo
  metadata, commits, PRs). Set `GITHUB_TOKEN`. Add issue-write scope only if
  you enable approval-gated issue creation.

When a provider is unavailable, use **manual event entry** and the sample
payloads in `fixtures/`.

---

## Repository layout

```
.
├── backend/              # FastAPI API + worker (Python)
│   ├── app/
│   │   ├── api/          # route handlers
│   │   ├── intake/       # webhook verification, redaction, normalization
│   │   ├── incidents/    # grouping + lifecycle
│   │   ├── integrations/ # GitHub REST client
│   │   ├── models/       # SQLAlchemy ORM
│   │   ├── orchestration/
│   │   │   ├── agents/   # 7 specialist agents + registry
│   │   │   ├── orchestrator.py
│   │   │   └── runner.py
│   │   ├── response/     # approval workflow, GitHub issue creation
│   │   ├── risk/         # deterministic risk scoring
│   │   ├── schemas/      # Pydantic request/response models
│   │   └── security/     # passwords, JWT, credential encryption
│   ├── migrations/       # Alembic versions
│   └── tests/
├── frontend/             # Next.js + TypeScript dashboard
│   ├── app/              # page routes
│   ├── components/       # UI components
│   └── lib/              # API client + auth
├── fixtures/             # sample Sentry/GitHub payloads
├── docs/                 # Software Requirements Specification
├── docker-compose.yml    # local PostgreSQL (pgvector)
└── .env.example          # all config variables
```

---

## Security notes

- **Secrets stay server-side.** Only `NEXT_PUBLIC_*` values reach the browser.
  Passwords are bcrypt-hashed; integration credentials are Fernet-encrypted.
- **`APP_SECRET`** signs tokens and encrypts credentials. Optional for local dev,
  **required in production**: `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
- **Workspace-scoped authorization.** Every endpoint only touches the caller's
  workspace.
- **Never commit `.env`.** Only `*.example` files are tracked.
