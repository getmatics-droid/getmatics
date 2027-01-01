# Shopify app configuration

`shopify.app.toml` holds the production settings of the getmatics Shopify app: app
URL, redirect URL, scopes, and the webhooks (`app/uninstalled`,
`app_subscriptions/update` and the three mandatory privacy topics), all on `https://app.getmatics.com`. The app itself runs in
the backend; this folder only pushes its configuration to Shopify.

On your computer (Windows PowerShell, Node.js 20+ installed):

```powershell
cd getmatics\shopify-app
# 1. Paste the app's Client ID (Dev Dashboard > your app > Settings) into
#    shopify.app.toml as client_id. It is public, not a secret.
npm install
npx shopify app deploy        # sign in to your Partner account when asked
```

`deploy` creates and releases a new app version with this configuration. Check it in
the Dev Dashboard (Versions). Change settings here, not in the dashboard, so they
are not overwritten by the next deploy.
