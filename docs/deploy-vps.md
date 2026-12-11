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

- Any provider with a plain Linux VM: Hetzner (cheapest in Europe; CX/CPX 2 vCPU,
  4 GB), DigitalOcean or Vultr (4 GB droplet). Ubuntu 24.04, 40 GB disk or more.
- Install Docker Engine with the compose plugin.
- Firewall: allow 22 (SSH, your IP if possible), 80 and 443. Nothing else: app, mcp
  and Postgres are not published.

## DNS

A records (and AAAA if the server has IPv6) for `getmatics.com`,
`www.getmatics.com`, `app.getmatics.com` and `mcp.getmatics.com`, all to the server.
Caddy gets the HTTPS certificates by itself once DNS points at the server.

## First deploy

```bash
git clone https://github.com/getmatics-droid/getmatics.git && cd getmatics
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
- Google OAuth client: redirect URI
  `https://app.getmatics.com/integrations/google-ads/callback`; authorised domain
  `getmatics.com`; homepage `https://getmatics.com/`, privacy policy
  `https://getmatics.com/privacy/`.

## Updates

```bash
cd getmatics && git pull
docker compose -f deploy/prod/compose.yml up -d --build   # migrations run first
docker image prune -f
```

A rebuild takes a few minutes; the running containers keep serving until the new
ones start, so the switch itself is a few seconds.

## Backups

The `backup` service writes `deploy/prod/backups/getmatics-YYYYMMDD-HHMM.dump`
every night at 02:30 (server time) and keeps 14 days. Copy them off the server too,
for example with the provider's snapshot/backup option (Hetzner Backups, DigitalOcean
Backups) or a daily `rsync`/`rclone` to storage elsewhere. Also keep a copy of
`deploy/prod/.env` (above all `CREDENTIALS_ENCRYPTION_KEY`) in a password manager.

Restore into an empty database:
```bash
docker compose -f deploy/prod/compose.yml exec -T db \
  pg_restore -U postgres -d getmatics --clean --if-exists --no-owner --role=getmatics \
  < deploy/prod/backups/getmatics-YYYYMMDD-HHMM.dump
```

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
