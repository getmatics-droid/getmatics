# Shopify setup and testing

getmatics reads orders, refunds, products and product costs from a Shopify store and
shows them on the **Sales** tab, on the Overview, in Insights, in business goals and
through the MCP tools `get_store_sales` and `get_top_products`. Access is read-only.
No customer names, emails, phone numbers or addresses are requested or stored
(protected customer data level 1 only); a customer is kept as Shopify's numeric id so
new and returning customers can be counted.

## How stores connect

One Shopify app (made in the Shopify Dev Dashboard) serves every store.

- While testing, leave the app's **distribution unset**. It can then be installed on
  development stores in your Partner organization without any review.
- At go-live, choose **Public distribution** (unlisted, no App Store listing needed)
  and submit the app for review. The distribution method cannot be changed later.
- A live store before the review is approved (for example your own store) can use a
  separate app with **custom distribution**, which works for that one store without
  review. Put it in `SHOPIFY_STORE_APPS` (see below); it is used only for that store.

A user connects a store in two ways, both ending on Shopify's approval page:

1. In getmatics: **Integrations > Shopify**, type the store's myshopify.com address
   (`your-store` or `your-store.myshopify.com`) and press **Connect**. That address
   can differ from the store's name (new stores often get a generated one such as
   `ab12cd-3x.myshopify.com`): find it in Shopify admin under **Settings > Domains**,
   or paste the admin link `admin.shopify.com/store/<handle>`. A wrong address ends on
   Shopify's "The page you're looking for could not be found" login page.
2. From Shopify: install the app from the Dev Dashboard or an install link. Shopify
   opens the app URL (`/integrations/shopify/install`), getmatics checks Shopify's
   signature, asks the user to sign in and pick a workspace, then starts approval.

After approval the store appears under Integrations and the first import starts.

## 1. Create the app (Dev Dashboard)

1. In the Shopify Dev Dashboard create an app named **getmatics**. Do not choose a
   distribution method.
2. Create a version with these settings:
   - **App URL**: `<APP_BASE_URL>/integrations/shopify/install`
   - **Embed app in Shopify admin**: off
   - **Redirect URLs**: `<APP_BASE_URL>/integrations/shopify/callback`
   - **Scopes**: `read_orders,read_all_orders,read_products,read_inventory,read_customers`
     (`read_inventory` gives product cost per item; `read_all_orders` gives orders
     older than 60 days; `read_customers` only lets the order carry the customer id)
   - **Webhooks API version**: `2026-10`
   - Webhooks: the Dev Dashboard has no fields for the compliance webhooks. They are
     set with the Shopify CLI, see "Webhooks and the review checks" below.
3. Release the version.
4. Under **API access > Protected customer data**, request access to protected
   customer data (level 1) and give the reason: "Counts new and returning customers
   and sales per order for the merchant's own reports. No names, emails, phone numbers
   or addresses are read." Leave every level 2 field (name, email, phone, address)
   unticked.
5. Copy the app's **Client ID** and **Client secret**.

Without a public https address Shopify may refuse `http://localhost:8000` as the app
or redirect URL. If it does, use a VS Code dev tunnel as for the ChatGPT tests: forward
port 8000 with visibility **Public**, set `APP_BASE_URL` to the tunnel address (no
trailing slash), use that address in the URLs above, and add
`<APP_BASE_URL>/auth/callback` to the WorkOS redirects. If the tunnel address changes,
update `.env`, the app version and WorkOS.

## 2. Keys in `.env`

```
SHOPIFY_CLIENT_ID=<client id>
SHOPIFY_CLIENT_SECRET=<client secret>
# Optional: a custom-distribution app for one live store before the review
SHOPIFY_STORE_APPS=your-store.myshopify.com=<client id>:<client secret>
```

`CREDENTIALS_ENCRYPTION_KEY` must be set (it already is if Google Ads works). Shopify
gives an access token that expires after an hour and a refresh token valid for 90 days
of inactivity; getmatics stores both encrypted and refreshes them automatically.
These are secrets: never commit `.env`.

## 3. Test on your development store (Windows PowerShell)

Give the dev store a few test orders first (Shopify admin > Orders > Create order,
mark as paid; add a **Cost per item** to some products and refund one order to see
every figure).

```powershell
cd getmatics
git pull
docker compose up -d --build          # starts db, app, mcp, sync; runs migrations
docker compose ps                     # all services should be "running"
```

Open `http://localhost:8000` (or your tunnel address), sign in, open a workspace,
go to **Integrations**, type your dev store address under **Shopify** and press
**Connect**. Approve on Shopify. You return to Integrations with "Shopify store
connected".

Watch the import:

```powershell
docker compose logs -f sync           # Ctrl+C to stop following
```

You will see `shopify sync step` lines with results such as `started:history`, then
`imported:history:<orders>`, then `started:products` and `imported:products:<n>`. The sync service does this
by itself every 30 seconds; to run it in the foreground until it is idle:

```powershell
docker compose exec sync python -m getmatics.sync shopify --max-minutes 15
```

Check the figures:

- **Sales** tab: net sales, orders, average order value, refunds, new vs returning
  customers, top products, sales by channel, and (if Google Ads is connected in the
  same currency) ad spend, total ROAS and cost per new customer.
- Compare with Shopify admin > Analytics > Reports > **Sales over time** for the same
  dates: getmatics net sales = gross sales - discounts - returns, without shipping
  and taxes, by the store's time zone. Cancelled orders are left out, and so are test
  orders unless **Include test orders in sales** is ticked on the store row (handy on a
  development store, where orders paid with the test gateway are test orders).
- Estimated profit appears only when at least 90% of units sold have a cost per item.
  A missing cost stays missing; it is never counted as zero.
- Look at the raw rows if a number differs:

```powershell
docker compose exec db psql -U getmatics -d getmatics -c "set app.bypass_rls = 'on'" -c "select name, order_date, subtotal, discounts, total, test, cancelled_at from shop_orders order by order_date desc limit 20;"
```

Changed or new orders are picked up every 30 minutes (`SHOPIFY_ORDER_REFRESH_MINUTES`),
products once a day; **Sync now** on the store row starts both at once. Changing the
history depth on the store row imports the longer period.

To test removal: **Disconnect** keeps the imported data; **Delete data** (org admins)
removes it. Uninstalling the app in Shopify marks the store "Reconnect needed".

## 4. Webhooks and the review checks

Shopify's automated checks "Provides mandatory compliance webhooks" and "Verifies
webhooks with HMAC signatures" send test webhooks to the app and expect 200 for a
correctly signed request and 401 for a bad signature. getmatics answers at
`<APP_BASE_URL>/integrations/shopify/webhooks` (one address for every topic). Two
things are needed for the checks to pass:

- the subscriptions must be in the app's configuration, which only the Shopify CLI
  can set (the Dev Dashboard has no fields for compliance webhooks);
- the address must be reachable over https while the checks run, so getmatics must
  be deployed, or running locally behind a tunnel.

Steps with a temporary tunnel (Windows PowerShell):

1. Start a tunnel to the local app and keep this window open:
   ```powershell
   winget install --id Cloudflare.cloudflared
   cloudflared tunnel --url http://localhost:8000
   ```
   It prints an address like `https://words-words.trycloudflare.com`. (A VS Code dev
   tunnel on port 8000 with visibility Public works too.)
2. In `.env` set `APP_BASE_URL` to that address (no trailing slash), add
   `<APP_BASE_URL>/auth/callback` to the WorkOS redirects, and restart:
   `docker compose up -d --force-recreate`.
3. Install the Shopify CLI (needs Node.js 20 or later): `npm install -g @shopify/cli@latest`.
4. Link the app's current configuration into a local folder (it is git-ignored):
   ```powershell
   mkdir shopify-app; cd shopify-app
   shopify app config link
   ```
   Sign in, pick your Partner organization and the getmatics app. This writes
   `shopify.app.toml` with the app's current settings.
5. In that file, set `application_url` to `<APP_BASE_URL>/integrations/shopify/install`,
   `redirect_urls` to `["<APP_BASE_URL>/integrations/shopify/callback"]`, and replace
   any `[webhooks]` section with:
   ```toml
   [webhooks]
   api_version = "2026-10"

   [[webhooks.subscriptions]]
   topics = ["app/uninstalled"]
   uri = "<APP_BASE_URL>/integrations/shopify/webhooks"

   [[webhooks.subscriptions]]
   compliance_topics = ["customers/data_request", "customers/redact", "shop/redact"]
   uri = "<APP_BASE_URL>/integrations/shopify/webhooks"
   ```
   (write the real address in place of `<APP_BASE_URL>`).
6. `shopify app deploy` and confirm. This releases a new app version with these
   settings.
7. With docker compose and the tunnel still running, run the automated checks again
   on the app's distribution / submission page. Deliveries appear under the app's
   **Logs** in the Dev Dashboard, and in `docker compose logs -f app`.

A quick tunnel gets a new address each time it starts. The review itself needs a
permanent address, so before submitting deploy getmatics (app.getmatics.com), put that
address in `shopify.app.toml` and run `shopify app deploy` again.

## 5. Go-live (later)

1. Deploy (see the VPS guide) so the app has its final https address, and update the
   app version URLs to it.
2. Set the app's distribution to **Public** (unlisted). This cannot be changed later.
3. Submit for review with: privacy policy URL, the compliance webhooks (section 4), demo
   store and getmatics demo login for the reviewer, the protected customer data
   (level 1) answers, and the reason for `read_all_orders` (reports cover up to 4
   years of history).
4. After approval, the Integrations **Connect** button should send users to the app's
   Shopify install page instead of asking for the store address (an App Store rule).
5. A custom-distribution app for a store outside your Partner organization needs the
   server's IP address on the app's IP allowlist (Shopify rule since 20 Nov 2026).

## Reference

- Sync: GraphQL bulk operations (Admin API `2026-10`). History in one export, then
  orders updated since the last run (with a 10 minute overlap) every 30 minutes, and
  products daily. An export that runs over 6 hours is cancelled and retried.
- Tables: `shopify_stores`, `shop_orders`, `shop_order_lines`, `shop_refunds`,
  `shop_products`, `shop_variants` (migration `0013_shopify`), all with Row Level
  Security like the Google Ads tables.
- Definitions (also returned by `get_metric_definitions`): see the docstring of
  `backend/src/getmatics/metrics/sales.py`.
