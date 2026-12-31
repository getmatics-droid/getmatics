# Production on one always-on server

One small server runs everything, always on (no cold starts):

```
                 ┌──────────── one server (2 vCPU, 4 GB) ─────────────┐
getmatics.com ──►│ Caddy ─► app   public pages (home, privacy, ...)   │
app.getmatics.com│   (HTTPS)  app   portal, sign-in, OAuth for ChatGPT  │
mcp.getmatics.com│        └► mcp   MCP server: mcp.getmatics.com/mcp   │
                 │           sync  Google Ads imports, sample data     │
                 │           db    Postgres 16 + nightly backups       │
                 └────────────────────────────────────────────────────┘
```

Files: `deploy/prod/compose.yml`, `deploy/prod/Caddyfile`, `deploy/prod/env.example`.
The marketing site (`site/`, now on new.getmatics.com) is the `site` service; see
[marketing-site.md](marketing-site.md).

**Fixed addresses.** The MCP server is `https://mcp.getmatics.com/mcp` and the OAuth
issuer is `https://app.getmatics.com`. These go into the ChatGPT listing; changing
the MCP address after publishing needs OpenAI support, so keep them.

**Why Postgres on the server, not Neon Free.** Neon Free gives 100 compute-hours a
month and always sleeps after 5 idle minutes. The sync worker checks its queue every
30 seconds, so the database never sleeps and would use about 180 hours a month:
it would stop mid-month. Postgres on the server costs nothing extra and is always
on. Neon's paid plan (or any managed Postgres) can replace it later by changing
`DATABASE_URL` and dropping the `db` and `backup` services.

## Server

- Any provider with a plain Linux VM: Hostinger KVM 2 (2 vCPU, 8 GB), Hetzner,
  DigitalOcean or Vultr. Ubuntu 24.04 without a control panel, 40 GB disk or more.
- Add your SSH public key in the provider's panel when creating the server
  (Hostinger: VPS > Settings > SSH keys), then harden it once (next section).

## Security

Run once on the fresh server, from your computer:

```bash
ssh root@SERVER 'bash -s' < deploy/prod/harden.sh
```

Then, keeping that session open, check `ssh deploy@SERVER` works in a new terminal.
From now on log in only as `deploy`. The script is safe to run again
(`curl -fsSL .../main/deploy/prod/harden.sh | sudo bash`): it only adds SSH keys,
never removes one.

Locked out? Use the provider's browser console (Hostinger: VPS > Browser terminal),
log in as root with the root password (reset it in the panel if needed), and add
your computer's public key (`type $env:USERPROFILE\.ssh\id_ed25519.pub` in
PowerShell shows it) as a new line in `/home/deploy/.ssh/authorized_keys`.

| Layer | How |
| --- | --- |
| Login | SSH keys only; password and root login off; only the `deploy` user may log in (`harden.sh`) |
| Brute force | fail2ban bans an IP for 1 hour after 5 failed SSH logins; ufw rate-limits SSH |
| Open ports | ufw allows only 22, 80, 443. In Docker only Caddy publishes ports (80/443); app, mcp, sync and Postgres are on a private Docker network with no published ports. Also enable the provider's own firewall (Hostinger: VPS > Security > Firewall) with the same three ports |
| Updates | unattended-upgrades installs Ubuntu security updates daily and reboots at 04:00 when needed; containers come back by themselves (`restart: unless-stopped`). Update the app and base images with the Updates steps below, about monthly |
| HTTPS | Caddy: Let's Encrypt certificates, renewed automatically, HTTP redirected to HTTPS, HSTS, nosniff, referrer policy |
| Secrets | Only in `deploy/prod/.env` on the server (`chmod 600`, git-ignored, never committed: the repository is public). Keep a copy in a password manager |
| Database | Postgres is reachable only from the Docker network. The app uses a non-superuser role that cannot bypass Row Level Security; the superuser password is only for maintenance |
| App | Production refuses to start without its secrets, uses secure cookies, hides the API docs, rate-limits sign-in, OAuth and MCP (docs/security-checklist.md) |
| Containers | The app runs as a non-root user inside its container |
| Backups | Nightly database dump, checked, kept 14 days on the server, plus an off-server copy and a failure alert once set up (below) |

## DNS

A records (and AAAA if the server has IPv6) for `getmatics.com`,
`www.getmatics.com`, `app.getmatics.com` and `mcp.getmatics.com`, all to the server.
Caddy gets the HTTPS certificates by itself once DNS points at the server.

## First deploy

```bash
# as the deploy user
git clone -b main https://github.com/getmatics-droid/getmatics.git && cd getmatics
cp deploy/prod/env.example deploy/prod/.env && chmod 600 deploy/prod/.env
# fill in every value (secrets: see the comments in the file)
docker compose -f deploy/prod/compose.yml up -d --build
docker compose -f deploy/prod/compose.yml ps        # all healthy, migrate exited 0
curl -fsS https://app.getmatics.com/readyz
curl -fsS https://mcp.getmatics.com/.well-known/oauth-protected-resource
```

Also set, outside the server:
- WorkOS (Production environment): redirect URI
  `https://app.getmatics.com/auth/callback`, sign-in page on the app domain, email +
  password allowed (needed for the ChatGPT reviewer login).
- Google OAuth client: redirect URIs
  `https://app.getmatics.com/integrations/google-ads/callback` and
  `https://app.getmatics.com/integrations/google/callback` (Google Analytics and
  Search Console, see docs/google-analytics-search-console.md); authorised domain
  `getmatics.com`; homepage `https://getmatics.com/`, privacy policy
  `https://getmatics.com/privacy/`.

## Moving WorkOS from Staging to Production

WorkOS keeps users per environment, so in Production everyone gets a new WorkOS
user id. getmatics keeps their accounts by matching the verified email while
`WORKOS_RELINK_BY_EMAIL=true`.

1. WorkOS dashboard: switch the environment (top left) to **Production** and finish
   its setup. Under **Redirects** add `https://app.getmatics.com/auth/callback` (and
   set it as default), sign-in endpoint `https://app.getmatics.com/auth/login`, logout
   redirect `https://getmatics.com/`. Under **Authentication** turn on the methods you
   want (Email + Password is needed for the ChatGPT reviewer).
   Production needs billing details in WorkOS (AuthKit itself is free up to 1 million
   monthly active users). Staging lends you WorkOS's own Google credentials;
   Production does not: under **Authentication > OAuth providers > Google** choose
   "Your app's credentials", copy the Redirect URI shown there into a new Google Cloud
   OAuth client (Web application, separate from the Google Ads client), and paste that
   client's ID and secret back into WorkOS.
2. Reviewers (ChatGPT, Shopify, Google): in Production create each reviewer user with
   the same email and password as in Staging, email marked verified, so the logins
   given in the review forms keep working without an email code.
3. Copy the Production **Client ID** and **API key** (API Keys page).
4. On the server, in `deploy/prod/.env`: set `WORKOS_CLIENT_ID`, `WORKOS_API_KEY`
   and `WORKOS_RELINK_BY_EMAIL=true`, then `docker compose -f compose.yml up -d`.
5. Each person signs in again (Production asks them to sign up once with the same
   email; it must be verified). They land in their existing workspaces.
6. When everyone who matters, reviewers included, has signed in, set `WORKOS_RELINK_BY_EMAIL=false` and
   run `up -d` again.

## Shopify

The Shopify app's settings live in `shopify-app/shopify.app.toml` (app URL
`https://app.getmatics.com/integrations/shopify/install`, redirect
`/integrations/shopify/callback`, scopes, and the webhooks `app/uninstalled`,
`customers/data_request`, `customers/redact`, `shop/redact` to
`/integrations/shopify/webhooks`). Push them from your computer once the server
answers on HTTPS: see `shopify-app/README.md`. Put the same app's Client ID and
secret in `deploy/prod/.env` and restart (`docker compose ... up -d`).

Check the webhook endpoint answers (an unsigned request must be refused):
```bash
curl -s -o /dev/null -w "%{http_code}\n" -X POST https://app.getmatics.com/integrations/shopify/webhooks
# 401
```
Shopify's own check: Dev Dashboard > your app > Monitoring / Webhooks, or trigger a
test with `npx shopify app webhook trigger --topic customers/redact --address https://app.getmatics.com/integrations/shopify/webhooks`.

## Updates

```bash
cd getmatics && git pull
docker compose -f deploy/prod/compose.yml up -d --build   # migrations run first
docker image prune -f
```

A rebuild takes a few minutes; the running containers keep serving until the new
ones start, so the switch itself is a few seconds.

## Backups

The `backup` service saves the whole database to
`deploy/prod/backups/getmatics-YYYYMMDD-HHMMSS.dump` every night at 02:30 (server
time), and once right after it starts if the last good backup is old. Each file is
read back completely before it counts as a backup. Files are kept 14 days, and old
ones are only deleted after a new one worked. A failed run is tried again every hour.

It runs as the `postgres` superuser: the app's own role is held back by Row Level
Security and cannot dump the database.

```bash
docker compose -f deploy/prod/compose.yml logs --tail 20 backup    # "backup saved: ..."
docker compose -f deploy/prod/compose.yml ps backup                # healthy = last run worked
docker compose -f deploy/prod/compose.yml exec backup sh /usr/local/bin/backup.sh once   # back up now
```

Two settings in `deploy/prod/.env` make it safe against losing the server. After
changing them run `docker compose -f deploy/prod/compose.yml up -d backup`, then the
"back up now" command above.

**1. Failure alert.** Create a free check at [healthchecks.io](https://healthchecks.io)
with period 1 day and grace 3 hours, and put its ping URL in `BACKUP_PING_URL`. It
emails you when a backup fails, and also when no backup arrives (server down).

**2. Copy off the server.** For example Cloudflare R2 (first 10 GB free):
1. R2 > Create bucket `getmatics-backups`. Keep it private.
2. R2 > Manage API tokens > Create: "Object Read & Write", only this bucket.
3. In `.env`: `BACKUP_S3_ENDPOINT` (`https://ACCOUNT_ID.r2.cloudflarestorage.com`),
   `BACKUP_S3_BUCKET`, `BACKUP_S3_ACCESS_KEY_ID`, `BACKUP_S3_SECRET_ACCESS_KEY`.
4. Bucket > Settings > Object lifecycle: delete objects after 30 days (more than the
   14 kept on the server, or deleted files are uploaded again).

Any S3-compatible storage works. The backups hold customer data: never make the bucket
public.

Also keep a copy of `deploy/prod/.env` (above all `CREDENTIALS_ENCRYPTION_KEY`) in a
password manager: without it, restored connections cannot be decrypted. Backups do not
contain it.

**What can still be lost:** changes made since the last backup, at most about a day.
Ads, store and website figures are imported again; settings, goals and new members
from that day are not.

**Restore.** This replaces the database with the backup. If anything goes wrong,
nothing is changed (`--single-transaction`):
```bash
docker compose -f deploy/prod/compose.yml stop app mcp sync
docker compose -f deploy/prod/compose.yml exec -T db \
  pg_restore -U postgres -d getmatics --clean --if-exists --no-owner --role=getmatics \
  --single-transaction < deploy/prod/backups/getmatics-YYYYMMDD-HHMMSS.dump
docker compose -f deploy/prod/compose.yml up -d
```
CI runs the backup, the off-server copy, this restore and the failure alerts on every
change (`deploy/prod/test-backup.sh`).

## Logs and checks

```bash
docker compose -f deploy/prod/compose.yml logs -f --tail 100 app mcp sync
```
Logs rotate at 5 x 20 MB per service. A free uptime monitor (for example
UptimeRobot) on `https://app.getmatics.com/readyz` and
`https://mcp.getmatics.com/healthz` emails you if either stops answering.

## Scaling, when needed

1. Bigger server (resize in the provider's console, a few minutes of downtime).
2. Move Postgres to a managed service (change `DATABASE_URL`).
3. Run `sync` on its own server, pointed at the same database.
4. Several app/mcp servers behind a load balancer. Before this step, move the
   in-memory rate limits to the database or Redis (docs/security-checklist.md).

## Sample data for the ChatGPT reviewer

After the reviewer user has signed in once:
```bash
docker compose -f deploy/prod/compose.yml exec app \
  python -m getmatics.demo_data create --email reviewer@getmatics.com
```
