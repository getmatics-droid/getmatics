# Paid plans (Stripe and Shopify)

| | Free | Pro |
| --- | --- | --- |
| Price | $0 | per workspace: $19.99 a month, or $179.88 a year ($14.99 a month) |
| Workspaces | 1 per account | each paid workspace |
| Data sources | all | all |
| History | last 30 days | everything imported |
| Insights | the 3 most urgent | all, business questions, Fix this week |
| In-app questions | 5 credits a week | `ASK_DAILY_LIMIT_PER_WORKSPACE` AI answers a day |
| ChatGPT and Claude | no | yes |
| CSV files, client reports | no | yes |

There is no trial. An account is the person who created the organization: their oldest
unpaid workspace is the free one, and any other unpaid workspace is locked (data kept,
nothing shown, synced or answered). Referral: the referrer gets 25 credits once, when
somebody who signed up with their link first pays. Earned credits do not expire.

Rules: `backend/src/getmatics/billing/plans.py` (decided on every request, nothing about
plans is stored) and `credits.py`. Prices: `billing/stripe.py`. Plans through Shopify:
`billing/shopify.py`. Cards, invoices and
cancelling are on Stripe's own pages; card details never reach getmatics.

## Who pays where

Shopify's App Store [requirement 1.2](https://shopify.dev/docs/apps/launch/shopify-app-store/app-store-requirements)
asks that store owners pay through Shopify. Each workspace pays in one place:

| | Pays through |
| --- | --- |
| No Shopify store | Stripe |
| Already paying through Stripe, then connects a store | Stripe, nothing changes |
| Connected a store first, then upgrades | Shopify, same price, on the store's Shopify bill |

Connecting a store never asks for money; a charge exists only after someone presses **Get
Pro**. Stores with their own app in `SHOPIFY_STORE_APPS` count as "no store" here.

## Turn on Shopify billing

Until `SHOPIFY_BILLING=true`, workspaces with a store have everything for free.

1. **Pricing method.** [Partner Dashboard](https://partners.shopify.com) > App distribution >
   getmatics > Distribution > Manage listing > Edit (English) > Pricing content > Manage >
   Settings: it must say **Manual pricing**. With "Shopify App Pricing", Shopify refuses the
   app's charges ("Managed Pricing Apps cannot use the Billing API" in the log).
2. **Plans in the listing**, same place: Free ($0) and Pro ($19.99 every 30 days, $179.88 a
   year). They are only shown; the amounts charged come from the code.
3. **Webhook.** Run `npx shopify app deploy` in `shopify-app/` so Shopify reports changes to
   plans. Without it they are noticed within a day.
4. **Try it.** Put your sign-in email in `SHOPIFY_BILLING_TEST` (and in `BILLING_ACCESS`
   unless that is `all`; not in `BILLING_EXEMPT`), restart, and upgrade a workspace with your
   development store. Its charges are always test charges.
5. **Everyone:** `SHOPIFY_BILLING=true`, restart.

## Try Stripe in test mode

Nothing changes for anyone else while you do this.

1. In Stripe, turn on **Test mode** (or a sandbox) and copy the secret key under
   Developers > API keys. It starts with `sk_test_`.
2. Put it in `deploy/prod/.env` on the server, never in the repository or a chat:

   ```
   STRIPE_SECRET_KEY=sk_test_...
   ```

3. Restart and run the setup once. It creates the product, both prices, the customer
   portal and the webhook in that Stripe account:

   ```
   docker compose -f deploy/prod/compose.yml up -d --build
   docker compose -f deploy/prod/compose.yml exec app python -m getmatics.billing setup
   ```

4. Add the `STRIPE_WEBHOOK_SECRET=...` line it prints to `.env`, plus:

   ```
   BILLING_ACCESS=your sign-in email
   BILLING_STARTS_ON=2026-12-30
   ```

5. Run `docker compose -f deploy/prod/compose.yml up -d` again. Open Settings > Billing &
   Plan and pay with card 4242 4242 4242 4242, any future date and any CVC.

A restricted key (`rk_...`) works too. It needs write access to Products, Prices, Customers,
Checkout Sessions, Customer portal and Webhook Endpoints, and read access to Subscriptions.
If one is missing, the app log says which (`stripe refused a request`).

To stop, empty `BILLING_ACCESS` and restart: everyone has everything again.

## Managed Payments

Stripe can be the seller of record: it works out, collects and files sales tax and VAT in
most countries, and handles disputes and payment support. Some accounts have this on by
default. The switch is in the Stripe Dashboard under
[Settings > Managed Payments](https://dashboard.stripe.com/settings/managed-payments). The
code never sets it, so it works either way and changing it only affects new subscriptions.

The setup gives the product the tax code Stripe requires (Software as a service, business
use) unless you chose one in the Dashboard, and marks prices as excluding tax. If checkout
fails with "the product tax code is missing", run the setup again.

With it on:

- Customers see "Sold through Link" at checkout, on receipts and as `LINK.COM*` on their
  card statement. Link is Stripe's own service. They may see prices in their own currency.
- They can also cancel or change the plan at link.com. The app follows through the webhook.
- Stripe can refund a payment within 60 days, and by default approves eligible requests
  without asking you. Support questions go to the support email in your Stripe settings:
  answer within 48 hours, or Stripe may refund.
- In countries Stripe doesn't cover, tax stays yours. See
  [the list](https://docs.stripe.com/payments/managed-payments/tax-compliance).

With it off, no tax is added and sales tax is yours to handle.

## Before charging customers

- [ ] `BILLING_EXEMPT` has the sign-in emails of the sample accounts used by the ChatGPT,
      Claude and Shopify reviewers. Without it they lose ChatGPT and Claude access.
- [ ] Your own email is in `BILLING_EXEMPT` too, if you don't want to pay for your workspaces.
- [ ] The Terms and Privacy Policy with the paid plans are deployed (`frontend/src/app/terms`
      and `privacy`). They promise a full refund within 14 days of a yearly payment: refund
      it in Stripe and cancel the subscription there.
- [ ] People who already use getmatics were told by email that the Free plan's limits will
      apply to them, and from when. The Terms promise this. `BILLING_STARTS_ON` can be set
      ahead of time.
- [ ] `STRIPE_SECRET_KEY` is the live key, the setup was run again with it, and the new
      `STRIPE_WEBHOOK_SECRET` is in `.env`. Test subscriptions are ignored from then on.
- [ ] Shopify billing is on (above), or you accept that store owners pay nothing yet.
- [ ] `BILLING_ACCESS=all`. It has no effect with a test key, so customers never see a
      test checkout.

## Good to know

- Everyone who pays, and where: `docker compose -f deploy/prod/compose.yml exec app python -m
  getmatics.billing list`.
- Shopify plans are cancelled in getmatics, or by removing the app from the store. The time
  already paid for stays Pro. Buying again before it ends starts with a free period of the
  same length, so nobody pays twice; Shopify's page calls that a trial.
- Refund a Shopify payment in the Partner Dashboard (search the store > the charge > Issue
  refund), then run `... python -m getmatics.billing end-shopify STORE.myshopify.com`.
- A store can't be disconnected while its plan renews, or nobody could cancel the plan. At
  Shopify a store has one plan per app: it can't pay for two workspaces.
- One Stripe customer per organization and one subscription, so one invoice, per
  workspace.
- A failed payment keeps Pro while Stripe retries. When it gives up, the workspace is
  Free or locked again.
- Monthly to annual is charged right away, less the unused days. Annual to monthly, and
  cancelling, take effect at the end of the paid time.
- A workspace can't be archived while its plan renews: cancel the plan first.
- Pages and answers in ChatGPT and Claude never sell plans (OpenAI's plugin rules).
- To change a price, edit `PRICES` in `billing/stripe.py` and run the setup again. People
  who already pay keep their price.
- Locally: `DEMO=ready DEMO_PLAN=free node dev/demo-server.mjs` in `frontend/` shows the
  screens without Stripe.
