# Marketing site (getmatics.com)

The marketing pages live in `site/`: an [Astro](https://astro.build) project that
builds plain HTML (scripts only add menus and movement). On the server it is the `site` service
in `deploy/prod/compose.yml`: Docker builds it with Node and serves the result with
nginx, behind Caddy. Nothing needs Node on your own computer.

```
new.getmatics.com ─► Caddy ─► site (nginx, static HTML)     now: preview, noindex
getmatics.com     ─► Caddy ─► app  (home, /privacy/, /terms/, /support/)   unchanged
app. / mcp.       ─► Caddy ─► app / mcp                                     unchanged
```

## What is set up for search engines and AI assistants

| Piece | Where |
| --- | --- |
| Title, description, canonical link (always `https://getmatics.com/...`), Open Graph | `src/layouts/Base.astro` |
| JSON-LD: Organization and SoftwareApplication on every page; pages can add more (FAQPage, Article) with the `jsonLd` prop | `src/layouts/Base.astro` |
| `robots.txt` allowing all crawlers, named: GPTBot, OAI-SearchBot, ChatGPT-User, ClaudeBot, Claude-SearchBot, Claude-User, PerplexityBot, Perplexity-User, Google-Extended | `public/robots.txt` |
| Sitemap, made on every build (`/sitemap-index.xml`) | `astro.config.mjs` |
| `llms.txt`: a short plain-text map of the site for AI assistants | `public/llms.txt` |
| noindex while on the preview host: `<meta name="robots">` (`SITE_INDEXABLE=false`) and an `X-Robots-Tag` header from Caddy | `src/site.ts`, `deploy/prod/Caddyfile` |

robots.txt does not block the preview on purpose: a crawler must be able to read a page
to see its noindex.

## First start (once)

1. Hostinger DNS: add an A record `new` pointing at the server IP.
2. On the server:
   ```bash
   cd ~/getmatics && git pull
   docker compose -f deploy/prod/compose.yml up -d --build site caddy
   ```
3. Open https://new.getmatics.com (the certificate can take a minute).

## Updating the site

After a change to `site/` is merged into main:

```bash
cd ~/getmatics && git pull
docker compose -f deploy/prod/compose.yml up -d --build site
```

Only the `site` container is rebuilt; the app keeps running.

## Later: moving the site to getmatics.com (not done yet)

Wait until Google OAuth verification, the Shopify app review and the ChatGPT directory
listing are approved: they point at `getmatics.com`, `/docs/`, `/privacy/`, `/terms/`, `/support/`
and the domain-check file. Those addresses keep working after the switch, because the
app still answers them; only everything else on getmatics.com goes to the new site.

1. In `deploy/prod/Caddyfile`, replace the `{$SITE_DOMAIN}` block with:
   ```caddy
   {$SITE_DOMAIN} {
   	import common
   	# Still from the app: docs and legal pages, their files, domain checks, API.
   	@app path /docs /docs/* /privacy /privacy/* /terms /terms/* /support /support/* /_next/* /favicon* /.well-known/* /api/* /healthz /readyz
   	handle @app {
   		reverse_proxy app:8080
   	}
   	# Everything else: the marketing site.
   	handle {
   		reverse_proxy site:80
   	}
   }
   ```
   and make the `{$SITE_PREVIEW_DOMAIN}` block a redirect:
   `redir https://{$SITE_DOMAIN}{uri} permanent` (or delete it and its DNS record).
2. In `deploy/prod/.env` set `SITE_INDEXABLE=true`.
3. On the server: `git pull`, then
   `docker compose -f deploy/prod/compose.yml up -d --build site caddy`.
4. Check: https://getmatics.com (new site, no `noindex` in the page source),
   https://getmatics.com/docs/, `/privacy/`, `/terms/`, `/support/` (app pages), and
   https://getmatics.com/.well-known/openai-apps-challenge.
5. Submit `https://getmatics.com/sitemap-index.xml` in Google Search Console.

The site's own pages must not use the paths kept by the app (`/docs/`, `/privacy/`, `/terms/`,
`/support/`, `/_next/`, `/favicon...`). The site's icon is `/icon.svg` for that reason.
Moving the legal pages into the site too is possible later, once nothing is under review.
