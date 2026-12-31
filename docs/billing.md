# Paid plans (Stripe)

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
plans is stored) and `credits.py`. Prices: `billing/stripe.py`. Cards, invoices and
cancelling are on Stripe's own pages; card details never reach getmatics.

## Try it in test mode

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

- [ ] The Shopify review is finished, and Shopify has confirmed in writing that merchants
      who come through its app may pay for getmatics with Stripe. Its App Store
      requirement 1.2.1 says app charges must use Shopify's own billing. The plan here:
      the Shopify app and connection are free on every plan, and a workspace with a store
      has the same Free and Pro plans, paid with Stripe, as any other.
- [ ] `BILLING_EXEMPT` has the sign-in emails of the sample accounts used by the ChatGPT,
      Claude and Shopify reviewers. Without it they lose ChatGPT and Claude access.
- [ ] Your own email is in `BILLING_EXEMPT` too, if you don't want to pay for your workspaces.
- [ ] Terms, privacy page and marketing site mention the plans, Stripe as payment
      processor, the referral cookie, refunds, and that prices exclude tax. With Managed
      Payments, say that Stripe (Link) is the seller, and match its refund rules.
- [ ] Customers know the date. `BILLING_STARTS_ON` can be set ahead of time.
- [ ] `STRIPE_SECRET_KEY` is the live key, the setup was run again with it, and the new
      `STRIPE_WEBHOOK_SECRET` is in `.env`. Test subscriptions are ignored from then on.
- [ ] `BILLING_ACCESS=all`. It has no effect with a test key, so customers never see a
      test checkout.

## Good to know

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
