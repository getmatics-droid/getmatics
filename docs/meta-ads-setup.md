# Meta Ads setup

getmatics reads Meta (Facebook and Instagram) ad accounts through the Marketing API,
read-only. Each ad account becomes an ad account in a workspace, next to Google Ads
accounts, and feeds Overview, Advertising, Insights, goals, CSV export and the MCP tools.

## 1. Create the Meta app (once)

In [developers.facebook.com/apps](https://developers.facebook.com/apps):

1. **Create app** > type **Business**. Use case: **Measure ad performance data with
   Marketing API** (or "Create & manage ads with Marketing API"; getmatics only reads).
   Link it to your business portfolio.
2. **App settings > Basic**
   - App domains: `app.getmatics.com`
   - Privacy policy URL: `https://getmatics.com/privacy/`
   - Terms of service URL: `https://getmatics.com/terms/`
   - User data deletion: instructions URL `https://getmatics.com/privacy/#meta`
   - Category: Business. Upload the app icon.
3. **Use cases > Customize > Permissions**: add `ads_read` (and `business_management`
   if offered) so they show "Ready for testing".
4. **Facebook Login for Business > Settings**: Valid OAuth redirect URIs
   - `https://app.getmatics.com/integrations/meta-ads/callback`
   - `http://localhost:8000/integrations/meta-ads/callback` (local testing)
5. **Configuration (optional).** Leave `META_CONFIG_ID` empty while the app has no
   business portfolio: getmatics then uses a plain Facebook login that asks for
   `ads_read` and `business_management` directly, and exchanges the token for a
   60-day one (the login row shows when it ends). This is what works in development
   mode (tested 2026-12-22). A Login for Business configuration created without a
   portfolio returned a system-user token holding only `public_profile`.
   Once the app belongs to a business portfolio you can create a configuration
   (**Facebook Login for Business > Configurations > Create**: General, System-user
   access token, Never, Ad accounts, ads_read + business_management) and set its ID
   as `META_CONFIG_ID` for non-expiring tokens.
6. Keep the app in **Development** mode for now and add each pilot user under
   **App roles > Roles** as Tester (they accept the invite in their Facebook account).

## 2. Server keys

Add to `deploy/prod/.env` on the server only (never commit them; the repo is public):

```
META_APP_ID=...          # App settings > Basic > App ID
META_APP_SECRET=...      # App settings > Basic > App secret
META_CONFIG_ID=          # optional, see step 5 (leave empty without a portfolio)
```

Then restart the app and sync containers:

```
docker compose up -d --force-recreate app sync
```

Optional: `META_API_VERSION` (default `v25.0`) and `META_SCOPES`
(default `ads_read,business_management`).

## 3. Connect

Integrations > **Meta Ads connection** > **Connect with Facebook**. Pick the business
portfolio and ad accounts in Meta's window, then choose which accounts to import and
how much history (up to 37 months). Per ad account, "What counts as a conversion" sets
the events used for Conversions, cost per conversion and ROAS (default purchases and
leads; changing it re-imports that account).

Each workspace has its own Meta connection: connecting in one workspace changes nothing in
the others, also when the same Facebook user connects both (Google logins, in contrast, are
shared by an organization's workspaces). An ad account is imported in one workspace at a
time; choosing one that another workspace imports asks to move it, with its history.
Disconnecting stops that workspace only. Meta can remove an app's permission only for the
whole Facebook user, so getmatics does that when the last connection of that user goes.

## How it syncs

- Same schedule as Google Ads: last 3 days every 6 hours (campaign level), last 30 days
  daily, last 90 days weekly, history in chunks.
- Reports: campaigns, ad sets, ads (settings); daily campaign, ad set, ad, event,
  device, country and Facebook/Instagram placement figures.
- Clicks are link clicks. Spend is converted from the account currency. Numbers can
  still change for up to 28 days (Meta's attribution), and recent days are flagged.
- Rate limits: when Meta says to wait, the job waits and retries (not counted as a
  failure). Requests that are too big are split by date automatically.
- An expired or removed token marks the login "Reconnect needed".

## Development mode limits (no Business Verification yet)

Without App Review, `ads_read` has **standard access**: only people with a role on the
app (admins, developers, testers) can connect, and only ad accounts they can access.
That covers your own ad account, client accounts in your business portfolio, and pilot
users added as testers.

To let anyone connect: complete **Business Verification** of the business portfolio
(needs a registered business, for example an FBR NTN sole proprietorship or an SECP
company), then request **Advanced access** to `ads_read` (and `business_management`)
in App Review with a screencast of the connect flow, and switch the app to **Live**.
The Marketing API access tier moves from Limited to Full after 500 successful calls in
15 days with under 15% errors.
