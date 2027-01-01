# Marketing site (getmatics.com)

The marketing pages live in `site/`: an [Astro](https://astro.build) project that
builds plain HTML (scripts only add menus and movement). On the server it is the `site` service
in `deploy/prod/compose.yml`: Docker builds it with Node and serves the result with
nginx, behind Caddy. Nothing needs Node on your own computer.

```
getmatics.com     ─► Caddy ─► site (nginx, static HTML)
                          └─► app  only /docs/, /support/, /privacy/, /terms/, their files,
                                   domain checks (/.well-known/) and /api/
new.getmatics.com ─► sends visitors to getmatics.com (it was the preview)
app. / mcp.       ─► Caddy ─► app / mcp
```

Old links to app pages on getmatics.com (`/app/`, `/login/`, `/signup/`, invite and
password links) are sent on to app.getmatics.com. The rules are in `deploy/prod/Caddyfile`.

## What is set up for search engines and AI assistants

| Piece | Where |
| --- | --- |
| Title, description, canonical link (always `https://getmatics.com/...`), Open Graph | `src/layouts/Base.astro` |
| JSON-LD: Organization and SoftwareApplication on every page; pages can add more (FAQPage, Article) with the `jsonLd` prop | `src/layouts/Base.astro` |
| `robots.txt` allowing all crawlers, named: GPTBot, OAI-SearchBot, ChatGPT-User, ClaudeBot, Claude-SearchBot, Claude-User, PerplexityBot, Perplexity-User, Google-Extended | `public/robots.txt` |
| Sitemap, made on every build (`/sitemap-index.xml`) | `astro.config.mjs` |
| `llms.txt`: a short plain-text map of the site for AI assistants | `public/llms.txt` |
| Listing in search results: on in production (`SITE_INDEXABLE: "true"`), off (`noindex`) in any other build | `deploy/prod/compose.yml`, `src/site.ts` |

## Updating the site

After a change to `site/` is merged into main:

```bash
cd ~/getmatics && git pull
docker compose -f deploy/prod/compose.yml up -d --build site
```

Only the `site` container is rebuilt; the app keeps running.

## The move to getmatics.com

Merging the change does nothing by itself. It happens on the server with:

```bash
cd ~/getmatics && git pull
docker compose -f deploy/prod/compose.yml up -d --build site
docker compose -f deploy/prod/compose.yml up -d --force-recreate caddy
```

`--force-recreate` is needed after every change to the Caddyfile: Caddy keeps reading
the old file otherwise. HTTPS drops for a few seconds while it restarts.

Google, Shopify, Meta and the ChatGPT directory have `getmatics.com`, `/docs/`, `/support/`,
`/privacy/`, `/terms/` and the domain-check file on record. The app still answers all of
them except the home page, which is now the website's.

Check afterwards:

1. https://getmatics.com shows the website, and its page source has no `noindex`.
2. https://getmatics.com/docs/, `/support/`, `/privacy/` and `/terms/` open.
3. https://getmatics.com/.well-known/openai-apps-challenge shows the ChatGPT token.
4. https://getmatics.com/login/ ends on app.getmatics.com and sign-in works.
5. Submit `https://getmatics.com/sitemap-index.xml` in Google Search Console.

**Going back:** revert the pull request on GitHub and run the same three commands. The
redirects are temporary ones, so browsers do not hold on to them.

The site's own pages must not use the paths kept by the app (`/docs/`, `/privacy/`, `/terms/`,
`/support/`, `/api/`, `/_next/`, `/favicon...`) or the ones sent to it (`/app/`, `/auth/`,
`/login/`, `/signup/`, `/r/`...). The site's icon is `/icon.svg` for that reason.
