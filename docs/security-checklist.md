# Security checklist

Status of the controls the Developer Guidelines ask for. "Tested" names the automated
test that proves it; run `uv run pytest` in `backend/`. Updated with each release.

## Tenant and workspace isolation

| Control | Status | Tested by |
| --- | --- | --- |
| Row Level Security enabled and forced on every tenant table | Done | `test_tenant_isolation.py` |
| Another organization cannot read any workspace endpoint (13 REST routes) or write to it | Done | `test_cross_tenant.py::test_rest_other_organization_sees_nothing` |
| Another workspace's ad account ids are not found in your workspace | Done | same |
| An analyst sees only workspaces they belong to inside one organization, and cannot manage | Done | `test_cross_tenant.py::test_analyst_limited_to_own_workspace_inside_one_organization` |
| An MCP token reaches one workspace only; no tool takes a workspace argument | Done | `test_cross_tenant.py::test_mcp_token_is_bound_to_one_workspace` |
| Removing a member stops their AI connection at the next call; expired tokens get 401 | Done | `test_cross_tenant.py::test_mcp_stops_when_member_is_removed_or_token_expires` |
| A sync job whose account belongs to another workspace is cancelled without fetching | Done | `test_cross_tenant.py::test_worker_refuses_a_job_whose_account_belongs_to_another_workspace` |
| Database tests run as a role without superuser or BYPASSRLS | Done | `conftest.py` asserts it |

## Credentials and tokens

| Control | Status | Tested by |
| --- | --- | --- |
| Google refresh tokens encrypted (Fernet); credentials table readable by system sessions only | Done | `test_google_ads.py` |
| AI access and refresh tokens stored as SHA-256 hashes; refresh tokens rotate; code reuse revokes | Done | `test_ai_connections.py` |
| PKCE S256 required; redirect URIs checked; consent page cannot be framed | Done | `test_ai_connections.py` |
| No secrets in the repository (public); secrets from `.env` locally, Secret Manager in production | Done | review |
| No tokens or secrets in the audit log | Done | `test_security.py` |
| Session cookie: signed, httpOnly, SameSite=Lax, Secure on HTTPS, 7 days | Done | `test_tokens.py`, `test_api.py` |
| Server-side session revocation | Open | P1 (sessions table or shorter cookie with renewal) |

## Abuse and injection

| Control | Status | Tested by |
| --- | --- | --- |
| CSV exports: cells starting with `= + - @` tab or CR are written as text | Done | `test_security.py::test_csv_cells_that_would_run_as_formulas_become_text` |
| Rate limits per minute, per instance: register 10, token 60, authorize 30, revoke 30 per IP; MCP 120 per token and 300 per IP | Done | `test_security.py` (limiter and app) |
| Registered AI clients never used are deleted after 24 hours | Done | `test_security.py::test_unused_registered_clients_are_forgotten_after_a_day` |
| Forwarded headers trusted from 127.0.0.1 only by default (`FORWARDED_ALLOW_IPS`); compose sets `*` for dev tunnels | Done | review |
| Production: set `FORWARDED_ALLOW_IPS` for the load balancer and confirm the client IP the rate limiter sees | Set to Caddy's fixed address in deploy/prod/compose.yml; confirm after deploy | P0-G deploy |
| Global rate limit across instances (Cloud Armor) | Open | when traffic warrants |

## Audit log

| Control | Status | Tested by |
| --- | --- | --- |
| Events: organization and workspace created, Google Ads connected, accounts updated, disconnected, sync requested, report exported, AI access granted and revoked | Done | `test_security.py::test_audit_log_records_actions_for_owners_only` |
| Written in the same transaction as the action | Done | `audit.record` |
| Readable by organization owners and admins only (`GET /api/organizations/{id}/audit-events`) | Done | same test |
| Append-only: no one can write in another user's name or organization, or edit events | Done | same test |
| Audit log screen in the portal | Open | P1 (Settings) |

## Operations (P0-G)

| Control | Status |
| --- | --- |
| HTTPS on a stable domain | Open |
| Separate production project, database and secrets | Open |
| Error reporting and alerts | Open |
| Backup restore tested | Done in CI (`deploy/prod/test-backup.sh`) |
| Data deletion on request (workspace, account) | Open (decision pending) |
