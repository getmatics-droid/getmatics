# getmatics

AI e-commerce intelligence platform. Phase 1: connect Google Ads, sync campaign data
into Postgres, and answer performance questions in ChatGPT through an MCP server.

The product has two parts that share one codebase and one database:

1. **SaaS web app** (`app` service): sign-in, businesses and workspaces, Google Ads
   connection, sync status, managing ChatGPT connections.
2. **ChatGPT plugin / MCP server** (`mcp` service): read-only tools over the synced data.

## Status

Milestone 1 (foundation) is in place: repository layout, Docker, configs per
environment, tenancy schema with Postgres Row Level Security, WorkOS AuthKit sign-in,
a minimal portal (create a business and workspaces), two seeded test organizations,
tests and CI. The `mcp` service only answers health checks until milestone 5.

## Layout

```
backend/                 Python 3.12, FastAPI, SQLAlchemy 2, Alembic (managed with uv)
  src/getmatics/
    config.py            settings from env vars (.env locally, Secret Manager on Cloud Run)
    db.py                engine; tenant_session / system_session (RLS identity)
    tenancy/             users, organizations, workspaces, memberships
    auth/                WorkOS AuthKit sign-in, signed session cookie
    app_service/         app service: portal API + serves the built portal
    mcp_service/         mcp service (tools arrive in milestone 5)
    seed.py              two test organizations
  alembic/               database migrations
  tests/                 unit, API and tenant-isolation tests
frontend/                Next.js portal, exported as static files
deploy/                  local Postgres init script
Dockerfile               one image; SERVICE=app or SERVICE=mcp
docker-compose.yml       local stack: Postgres, migrations, app, mcp
```

## Secrets

This repository is public. **Never commit secrets.** Copy `.env.example` to `.env`
(git-ignored) and fill in real values there. In production, store
`DATABASE_URL`, `WORKOS_API_KEY` and `SESSION_SECRET` in Google Secret Manager and
expose them to Cloud Run as environment variables.

## One-time WorkOS setting

In the WorkOS dashboard (Staging), Redirects: add `http://localhost:8000/auth/callback`
as a redirect URI. Each deployed app service needs its own `<APP_BASE_URL>/auth/callback`.

## Run locally

With Docker:

```bash
cp .env.example .env          # fill in WORKOS_CLIENT_ID, WORKOS_API_KEY, SESSION_SECRET
docker compose up --build     # Postgres, migrations + seed, app on :8000, mcp on :8001
```

Open http://localhost:8000, sign in, create a business.

Without Docker (needs Python 3.12+, [uv](https://docs.astral.sh/uv/), Node 22 and a
Postgres you can reach, for example a Neon dev branch):

```bash
cp .env.example .env          # set DATABASE_URL too
cd frontend && npm ci && npm run build && cd ..
cd backend && uv sync
uv run alembic upgrade head
uv run python -m getmatics.seed          # optional test data
uv run uvicorn getmatics.app_service.main:app --reload --port 8000
```

For portal work with hot reload, also run `npm run dev` in `frontend/` and open
http://localhost:3000; it proxies `/api` and `/auth` to port 8000. Sign-in still
returns to port 8000, so then open port 3000 again.

## Tests

The tests need an empty Postgres database owned by a role that is **not** a superuser
(superusers skip Row Level Security, so isolation tests would prove nothing).
`deploy/postgres-init.sql` creates one; with the compose database running:

```bash
cd backend
TEST_DATABASE_URL=postgresql://getmatics:getmatics@localhost:5432/getmatics_test uv run pytest
uv run ruff check . && uv run ruff format --check .
```

## Environments

`ENVIRONMENT` is `dev`, `staging` or `production`. Staging and production refuse to
start without the WorkOS settings and a 32+ character `SESSION_SECRET`. Use a separate
Neon branch and WorkOS environment for each.

## Tenant isolation

Every tenant table has Row Level Security enabled and forced. Each request runs in a
transaction that sets `app.user_id`; the policies only return organizations and
workspaces that user belongs to. Background work (seeding, sync jobs) uses
`system_session()`, which sets `app.bypass_rls`. Never use it for a user request.
`tests/test_tenant_isolation.py` checks that two seeded organizations cannot read or
change each other's data, even with unfiltered SQL.

## Deploying (not done yet)

Planned for Google Cloud Run: the same image as two services, `app` (`SERVICE=app`) and
`mcp` (`SERVICE=mcp`), plus a Cloud Run job for sync from milestone 3. Run
`alembic upgrade head` against Neon before each release. Deployment steps will be
added when we deploy.
