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
| Backups | Nightly database dump kept 14 days on the server, plus an off-server copy (below) |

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
- Google OAuth client: redirect URI
  `https://app.getmatics.com/integrations/google-ads/callback`; authorised domain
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
2. Copy the Production **Client ID** and **API key** (API Keys page).
3. On the server, in `deploy/prod/.env`: set `WORKOS_CLIENT_ID`, `WORKOS_API_KEY`
   and `WORKOS_RELINK_BY_EMAIL=true`, then `docker compose -f compose.yml up -d`.
4. Each person signs in again (Production asks them to sign up once with the same
   email; it must be verified). They land in their existing workspaces.
5. When everyone who matters has signed in, set `WORKOS_RELINK_BY_EMAIL=false` and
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

The `backup` service writes `deploy/prod/backups/getmatics-YYYYMMDD-HHMM.dump`
every night at 02:30 (server time) and keeps 14 days. Copy them off the server too,
so a lost server does not mean lost data. Two options:

- **Provider backups**: Hostinger includes weekly VPS backups; Hetzner and
  DigitalOcean sell them as an add-on. Simple, but weekly and on the same provider.
- **Daily copy to object storage** (recommended, a few cents a month): create a
  bucket on Cloudflare R2 or Backblaze B2 with a key limited to that bucket, then
  ```bash
  sudo apt-get install -y rclone
  rclone config            # add a remote named "offsite" (S3 compatible)
  crontab -e               # as deploy, add:
  # 0 4 * * * rclone copy ~/getmatics/deploy/prod/backups offsite:getmatics-backups --max-age 48h
  ```
  Set a lifecycle rule on the bucket to delete files older than 30 days.

Also keep a copy of `deploy/prod/.env` (above all `CREDENTIALS_ENCRYPTION_KEY`) in a
password manager: without it, restored Google connections cannot be decrypted.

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
