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
tests and CI.

Milestone 2 (connect Google Ads) adds Google OAuth, encrypted refresh tokens, account
discovery through manager (MCC) accounts, account selection with history depth per
account, and connection states (connected, reconnect needed, needs attention,
disconnected).

Milestone 3 (sync engine) imports the selected accounts: a job queue in Postgres,
backfill 6 months per query (newest first), scheduled re-fetch for late conversions
using as few API operations as possible, coverage per report, retries,
Google Ads API quota tracking, a sync status view, and CSV export of every report.

Milestone 4 adds the metrics layer (`backend/src/getmatics/metrics`) that every
answer uses, and the portal's Performance views.

Milestone 5 adds the MCP server and AI connections: an OAuth 2.1 authorization server
in the `app` service (consent screen that picks one workspace, PKCE, Client ID
Metadata Documents for ChatGPT, dynamic registration for other clients, rotating
refresh tokens), read-only MCP tools in the `mcp` service, and the portal's AI
connections tab to see and revoke connections. See "ChatGPT and MCP" below.

Insights (`metrics/insights.py`) is a rule-based engine on top of the metrics layer:
campaigns that perform well or waste budget (with estimated waste), alerts, ranked
recommendations, and answers to a fixed list of business questions, each marked
answered, partial (Google Ads only) or unavailable until the data source it needs is
connected. Thresholds are in `RULES` and shown in the portal. The portal's Insights tab,
the dashboard's attention strip and flagged tiles, and the `get_insights` MCP tool all
use it. `python -m getmatics.metrics.insights < figures.json` runs the rules on plain
figures (the demo server uses this).

## Layout

```
backend/                 Python 3.12, FastAPI, SQLAlchemy 2, Alembic (managed with uv)
  src/getmatics/
    config.py            settings from env vars (.env locally, Secret Manager on Cloud Run)
    db.py                engine; tenant_session / system_session (RLS identity)
    tenancy/             users, organizations, workspaces, memberships
    integrations/        connections to ad platforms (encrypted credentials, ad accounts)
      google_ads/        Google OAuth + Google Ads API (REST), account discovery
    auth/                WorkOS AuthKit sign-in, signed session cookie
    sync/                job queue, planner, worker, report definitions, CSV export
    app_service/         app service: portal API + serves the built portal
    metrics/             metric definitions, data-quality tags, query services, insights
    oauth/               OAuth server for AI connections (clients, consent, tokens)
    mcp_service/         mcp service: MCP server (Streamable HTTP at /mcp) and its tools
    seed.py              two test organizations
  alembic/               database migrations
  tests/                 unit, API and tenant-isolation tests
frontend/                Next.js portal, exported as static files
deploy/                  local Postgres init script
Dockerfile               one image; SERVICE=app or SERVICE=mcp
docker-compose.yml       local stack: Postgres, migrations, app, mcp
```

## Secrets

**Never commit secrets.** Copy `.env.example` to `.env`
(git-ignored) and fill in real values there. In production, store
`DATABASE_URL`, `WORKOS_API_KEY`, `SESSION_SECRET`, `GOOGLE_OAUTH_CLIENT_SECRET` and
`CREDENTIALS_ENCRYPTION_KEY` in Google Secret Manager and
expose them to Cloud Run as environment variables.

## One-time WorkOS setting

In the WorkOS dashboard (Staging), Redirects: add `http://localhost:8000/auth/callback`
as a redirect URI. Each deployed app service needs its own `<APP_BASE_URL>/auth/callback`.
The sign-in pages are our own; see [docs/sign-in.md](docs/sign-in.md) for the other WorkOS
settings and for testing without a WorkOS account.

## Google Ads setup

Since September 2026 the Google Ads API has no developer token: the access level
(Test, Explorer, Basic, Standard) belongs to the Google Cloud project that owns the
OAuth client. Explorer access is enough to read real accounts in Phase 1.

In the Google Cloud console, in the project that has the Google Ads API enabled and
Explorer access:

1. **Google Auth Platform > Data access**: add the scope
   `https://www.googleapis.com/auth/adwords` (plus `openid` and `email`).
2. **Google Auth Platform > Clients > Create client**, type **Web application**.
   Under **Authorized redirect URIs** add
   `http://localhost:8000/integrations/google-ads/callback`.
   Each deployed app service needs its own `<APP_BASE_URL>/integrations/google-ads/callback`.
   Copy the client secret right away: Google shows it only once. A new redirect URI
   can take from 5 minutes to a few hours to work (until then: `redirect_uri_mismatch`).
3. Put the client ID and secret in `.env` as `GOOGLE_OAUTH_CLIENT_ID` and
   `GOOGLE_OAUTH_CLIENT_SECRET`, and generate `CREDENTIALS_ENCRYPTION_KEY` (see
   `.env.example`).

While the app is unverified, Google shows "Google hasn't verified this app" on the
consent screen: choose **Advanced**, then **Go to ... (unsafe)**. Keep the consent
screen "In production"; in "Testing" Google expires refresh tokens after 7 days.

Then open a workspace in the portal and choose **Connect Google Ads**. Sign in with
the Google user that can see your ads accounts. Accounts under a manager account are
listed with it; tick the client accounts to import and pick how much history (6
months by default; up to 37 months daily; 4 years with monthly totals before that).

## Syncing data

The `sync` service (docker compose) imports data for the accounts ticked in the
portal. It starts within seconds of saving a selection and then:

- every 6 hours refreshes campaign performance for the last 3 days (one API
  operation per account);
- once a day refreshes settings (campaigns, ad groups, ads, keywords, conversion
  actions, asset groups) and every report for the last 30 days, and once a week for
  the last 90 days, because Google keeps updating conversions after the click;
- skips reports an account cannot have (no asset-group queries without Performance
  Max, no product queries without Shopping or Performance Max, no keyword or search
  term queries without Search or Display);
- backfills history 6 months per query, newest first, until the requested depth
  (6 months by default, up to 37 months daily; beyond that, monthly totals per
  campaign);
- stops for the day at `GOOGLE_ADS_DAILY_OPERATION_LIMIT` requests (2,880 for Explorer
  access) and continues after midnight UTC.

Reports synced: campaign, ad group, ad, keyword and search term performance per day;
conversions per campaign and conversion action (so leads, calls and purchases can be
told apart; Google allows only conversion metrics with that segment); device, country
(Google geo target id) and hour-of-day breakdowns per campaign; Performance Max asset
groups; products (Shopping and Performance Max); monthly campaign totals. Conversion
actions are stored with their counting type, attribution model and lookback windows.
Each report can be downloaded as CSV from the workspace's Reports tab.

## Monthly client reports

Reports > **Monthly client report** (or **Report** on a client's row in the agency
overview) opens `/app/report/`: one calendar month of a workspace with the agency's logo,
name, color and contact line, set in Settings > Organization > Report branding. **Save as
PDF** uses the browser's print dialog; the PDF does not name getmatics. Sections follow
the connected sources (Shopify, Google Ads, Meta Ads, Google Analytics, Search Console),
and the month is compared with the calendar month before it. Owners, admins and managers
can edit the summary and add next steps; analysts can open and save the report; viewers
and client viewers cannot open it. Code: `metrics/client_report.py`.

## Shopify

A workspace can connect Shopify stores (Integrations > Shopify, or the app's install
link). getmatics imports orders, refunds, products and product costs through GraphQL
bulk operations (history once, then changed orders every 30 minutes and products
daily) and shows them on the **Sales** tab, the Overview, Insights, business goals and
the MCP tools `get_store_sales` and `get_top_products`. Net sales exclude shipping,
taxes, test and cancelled orders; total ROAS is shown only when the store and Google
Ads use the same currency; estimated profit only when at least 90% of product sales have
a cost, from Shopify or from the average margin the owner enters. Profit also takes off
the costs in Settings > Your costs; the one definition is in
`backend/src/getmatics/metrics/profit.py`. No customer names, emails or addresses are read.
`python -m getmatics.sync shopify` runs the store sync in the foreground. App setup,
keys and terminal test steps: [docs/shopify-setup.md](docs/shopify-setup.md).

## Meta Ads

A workspace can connect Meta (Facebook and Instagram) ad accounts with Facebook Login
for Business, read-only (`ads_read`, plus `business_management` to list accounts shared
through business portfolios). Meta accounts are `ad_accounts` rows with
`platform = 'meta_ads'` and their data goes into the same `gads_*` tables as Google
Ads (ad sets as ad groups; link clicks as clicks; Facebook / Instagram / ... placements
as campaign segments), so Overview, Advertising, Insights, goals, CSV export and the MCP
tools work for both, with a `platform` filter (`google_ads`, `meta_ads`, or all).
Conversions are the events chosen per ad account (default purchases and leads); every
other event counts in All conversions. Conversions are never added across platforms in
the assistant's answers. App setup, keys and the development-mode limits:
[docs/meta-ads-setup.md](docs/meta-ads-setup.md).

## Paid plans

Free and Pro (per workspace, with Stripe) are built but off until `BILLING_ACCESS` and
`BILLING_STARTS_ON` are set. What each plan includes, how to try it in Stripe's test mode
and the go-live checklist: [docs/billing.md](docs/billing.md).

## Checking imported data against Google Ads

`python -m getmatics.reconcile` re-runs each report's query live for a period and
compares Google's totals with the database, per report row (campaign, keyword, device
and so on) and for the account total from Google's `customer` resource. Impressions,
clicks and cost must match exactly. Conversion differences are listed and labelled as
possible late conversions when the period is within Google's 90-day window. It uses
up to 12 API operations per account and period (more for reports over 10,000 rows),
counted like the sync's.

With docker compose (Windows PowerShell works the same):

```powershell
docker compose exec sync python -m getmatics.reconcile --out /tmp/reconcile.csv
docker compose cp sync:/tmp/reconcile.csv .
```

Default periods are `last_7_days`, `last_month` and `last_6_months` (each ends
yesterday in the account's time zone). Choose others with `--preset` (repeatable) or
`--start 2026-11-01 --end 2026-11-30`, and narrow with `--account 123-456-7890`,
`--workspace <id>` or `--report search_term_daily`. It prints a summary per account,
period and report, writes every difference to the CSV, and exits with status 1 when
impressions, clicks or cost differ. It reads the database without tenant limits, so it
is an operator tool only.

Without Docker: `uv run python -m getmatics.sync loop`. On Cloud Run the same image
runs as a job, `python -m getmatics.sync run`, started hourly by Cloud Scheduler.

## Run locally

With Docker:

```bash
cp .env.example .env          # fill in WORKOS_CLIENT_ID, WORKOS_API_KEY, SESSION_SECRET
docker compose up --build     # Postgres, migrations + seed, app on :8000, sync, mcp on :8001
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

To click through every portal screen without WorkOS, Google or Postgres, run the demo
server: `cd frontend && npm run demo` (starts at onboarding as a new user), or build once
and run `DEMO=ready node dev/demo-server.mjs` (opens with imported sample data). It serves
the built portal with a fake API on http://localhost:4000. The design rules the portal
follows are noted at the top of `frontend/src/app/globals.css`.

## ChatGPT and MCP

The `mcp` service is a remote MCP server (official MCP Python SDK, Streamable HTTP,
stateless) at `<MCP_BASE_URL>/mcp`. Every request needs a bearer token from the app
service's OAuth server; without one it answers 401 with a pointer to
`/.well-known/oauth-protected-resource`, which tells the client where to sign in.

| Tool | Answers |
| --- | --- |
| `get_account_overview` | accounts, currency, time zone, today's date, dates with data, last sync |
| `get_performance_summary` | totals per account and overall vs the previous period |
| `get_performance_trend` | day / week / month series |
| `get_performance_report` | ranked campaigns, ad groups, ads, keywords, search terms, asset groups, products |
| `get_performance_breakdown` | device, country, hour, day of week |
| `find_campaigns_and_ads` | ids of campaigns, ad groups, ads, keywords by name |
| `get_metric_definitions` | how each metric is calculated |

All tools are annotated read-only (`readOnlyHint` true, `destructiveHint` false,
`openWorldHint` false) and declare an `oauth2` security scheme with scope
`analytics.read`. The workspace comes from the consent screen, never from a tool
argument, and queries run with the user's Row Level Security identity.

OAuth endpoints (app service): `/.well-known/oauth-authorization-server`,
`/oauth/authorize`, `/oauth/token`, `/oauth/register`, `/oauth/revoke`. Tokens are
random strings stored as SHA-256 hashes; access tokens last 1 hour, refresh tokens 60
days and rotate on every use. Revoking in the portal stops the next tool call.

### Try it with MCP Inspector (Windows PowerShell)

With `docker compose up` running and a workspace that has imported data:

```powershell
npx @modelcontextprotocol/inspector
```

In the Inspector page choose transport **Streamable HTTP**, URL
`http://localhost:8001/mcp`, and press **Connect**. It discovers the OAuth server,
registers itself, and opens the getmatics consent page; sign in, pick the workspace and
press Allow. Then open **Tools**, press **List Tools** and run any tool. The
connection appears under AI connections in the portal, where Revoke ends it.

### Try it from ChatGPT through a tunnel

ChatGPT needs public HTTPS addresses. A VS Code dev tunnel (Ports panel) works for
testing: forward ports 8000 and 8001 with visibility **Public**, then in `.env` set
`APP_BASE_URL` to the 8000 tunnel address and `MCP_BASE_URL` to the 8001 one (no
trailing slash), add `<APP_BASE_URL>/auth/callback` to WorkOS redirects and
`<APP_BASE_URL>/integrations/google-ads/callback` to the Google OAuth client, and run
`docker compose up -d --force-recreate`. In ChatGPT (Pro or Business plan) add a
custom MCP server with `<MCP_BASE_URL>/mcp` and OAuth. If the tunnel address changes,
repeat these steps and reconnect.

### Publish in the ChatGPT plugin directory

The public listing (so anyone, on any ChatGPT plan the directory allows, can connect
getmatics without adding a custom MCP server) is described step by step in
[docs/chatgpt-directory.md](docs/chatgpt-directory.md): the package in
`chatgpt-plugin/`, the reviewer's sample-data login (`python -m getmatics.demo_data`),
the Privacy/Terms/Support pages and the domain check. Manual connection keeps working
alongside it for testing.

## Tests

The tests need an empty Postgres database owned by a role that is **not** a superuser
(superusers skip Row Level Security, so isolation tests would prove nothing).
`deploy/postgres-init.sql` creates one; with the compose database running:

```bash
cd backend
TEST_DATABASE_URL=postgresql://getmatics:getmatics@localhost:5432/getmatics_test uv run pytest
uv run ruff check . && uv run ruff format --check .
```

`uv run pytest -n 2 --dist loadfile` is faster; it needs the databases
`getmatics_test_gw0` and `getmatics_test_gw1`, with the same owner.

Pull requests run only the checks for what they change (`paths` in each file of
`.github/workflows/`). When a test starts to read files from another folder, add that
folder there.

## Environments

`ENVIRONMENT` is `dev`, `staging` or `production`. Staging and production refuse to
start without the WorkOS settings and a 32+ character `SESSION_SECRET`. Use a separate
Neon branch and WorkOS environment for each.

## Security

Controls and the tests that prove them are listed in
[docs/security-checklist.md](docs/security-checklist.md). In short: an audit log
(`audit_events`, readable by organization owners and admins at
`GET /api/organizations/{id}/audit-events`), per-minute rate limits on the OAuth and
MCP endpoints, CSV cells that could run as spreadsheet formulas written as text, and
forwarded headers trusted only from `FORWARDED_ALLOW_IPS` (127.0.0.1 in the image,
`*` in docker compose for dev tunnels).

## Tenant isolation

Every tenant table has Row Level Security enabled and forced. Each request runs in a
transaction that sets `app.user_id`; the policies only return organizations and
workspaces that user belongs to. Background work (seeding, sync jobs) uses
`system_session()`, which sets `app.bypass_rls`. Never use it for a user request.
`tests/test_tenant_isolation.py` checks that two seeded organizations cannot read or
change each other's data, even with unfiltered SQL.

## Deploying (not done yet)

One always-on server runs the same image as `app`, `mcp` and `sync`, with Postgres,
nightly backups and Caddy for HTTPS on getmatics.com, app.getmatics.com and
mcp.getmatics.com: see [docs/deploy-vps.md](docs/deploy-vps.md) and `deploy/prod/`.
