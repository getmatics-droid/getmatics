# Google Analytics 4 and Search Console

getmatics imports website traffic from Google Analytics 4 and organic Google Search
performance from Search Console, read-only. They show on the **Website** tab, as a
"Website and search" strip on Overview, under **Integrations**, and to ChatGPT and
Claude through the MCP tools `get_website_traffic` and `get_search_performance`.

## How it works

- Each product is connected on its own (Integrations > Google Analytics 4 / Search
  Console > Connect), with only its own read-only scope:
  - Google Analytics: `https://www.googleapis.com/auth/analytics.readonly`
  - Search Console: `https://www.googleapis.com/auth/webmasters.readonly`
  Connecting them never asks for Google Ads access, and connecting Google Ads never
  asks for these.
- A Google login is shared by the organization's workspaces (like Google Ads logins).
  Each workspace then adds the GA4 properties / Search Console sites it wants
  ("Add property" / "Add site"). Removing one deletes its imported figures (they can
  be imported again); disconnecting a login revokes it at Google and keeps the data.
- The sync loop (`python -m getmatics.sync loop`) takes one step per source every
  30 seconds: the most recent days are re-read every 6 hours (GA4: 4 days, Search
  Console: 10 days, because both revise recent figures), and history is imported
  newest first in chunks (GA4: 90 days, Search Console: 30 days) until the chosen
  depth is reached (GA4 up to 48 months, Search Console up to 16 months, its limit).
- Stored per day: GA4 totals, channel + source/medium, landing page; Search Console
  totals, query, page (clicks, impressions, impression-weighted position). Tables
  `web_sources`, `ga_*`, `gsc_*` (migration 0015), with the same Row Level Security
  as the other synced data.

## Google Cloud setup (same project and OAuth client as Google Ads)

1. **Enable the APIs** (APIs & Services > Library):
   - Google Analytics Admin API (lists properties)
   - Google Analytics Data API (reports)
   - Google Search Console API
2. **Add the redirect URI** to the existing OAuth client (APIs & Services >
   Credentials > the web client):
   `https://app.getmatics.com/integrations/google/callback`
   (locally: `http://localhost:8000/integrations/google/callback`).
3. **Add the scopes** to the consent screen (Google Auth Platform > Data access >
   Add or remove scopes): `.../auth/analytics.readonly` and
   `.../auth/webmasters.readonly`. Both are *sensitive* scopes, so they need Google's
   verification before outside users see a normal consent screen. Until then, users
   see "Google hasn't verified this app" (they can continue under Advanced) and the
   app is limited to 100 users for those scopes. Test users and the project owner
   can use it straight away.
4. Verification: Google reviews sensitive scopes in the Verification Center. Each
   scope needs a justification and the demo video must show it being used:
   - analytics.readonly: "Read website sessions, channels, landing pages and key
     events of GA4 properties the user chooses, to show them in getmatics reports
     and answer their questions in ChatGPT/Claude. Read-only; nothing is changed."
   - webmasters.readonly: "Read Google Search clicks, impressions, queries and
     positions of Search Console sites the user chooses, for the same reports.
     Read-only."
   Demo video: connect Google Analytics from Integrations (show the consent screen
   with the scope), add a property, open the Website tab; the same for Search
   Console.

## In summaries and answers

`metrics/web_insights.py` brings this data into the Intelligence summaries (Overview,
Sales, Website) and the in-app questions. Everything is worked out by fixed rules.

- **Why did my sales change?** Net sales = visits x orders per visit x net sales per
  order, so a change splits exactly into those three parts. It needs one store and one
  GA4 property, both periods imported, visits recorded on 90% of days, 30 orders and at
  least 80% of orders from the online store. Otherwise the answer says what is missing.
- With several properties or sites, answers use the busiest one and say so.
- Search Console is 2-3 days behind, so its changes compare the same number of days.
- **None of it is sent to Gemini.** Limited Use covers these scopes even for summed
  data, and Gemini's free tier lets Google use what is sent to improve its products,
  with human review. Website questions get the built-in answer instead
  (`ask.website_answer`), and `ask.without_website` strips the figures from every
  other question. Sending them would need Gemini's paid tier and a new privacy text.

## Switching it on: `GOOGLE_WEB_ACCESS`

Google asks live apps not to send users to unverified scopes. So the feature is off
by default and is switched on per person with `GOOGLE_WEB_ACCESS` in the server's
`.env`:

- empty (default): off for everyone (no Website tab, no Connect buttons; the connect
  and add endpoints answer 404)
- `you@example.com,other@example.com`: only these getmatics sign-in emails (staging
  inside the production app, for testing and the verification demo video)
- `all`: everyone (set this once Google has approved both scopes)

It also uses `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` and
`CREDENTIALS_ENCRYPTION_KEY`. Deploy as usual with
`docker compose -f deploy/prod/compose.yml up -d --build` (migration 0015 runs first,
and the `sync` service restarts with the new step).

## Quotas

- GA4 Data API: each sync step makes 3 report requests per property (well within the
  standard property's daily token quota for small and medium sites).
- Search Console API: 3 queries per site per step, up to 25,000 rows per page and
  100,000 query / page rows per step.
