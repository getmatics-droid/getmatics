"""python -m getmatics.billing setup      one-time Stripe setup
python -m getmatics.billing list       every paying workspace, and where it pays
python -m getmatics.billing end-shopify STORE
    after refunding a store in the Shopify Partner Dashboard: cancel its plan and end Pro
    today. STORE is its myshopify.com address.

Setup:
With STRIPE_SECRET_KEY set, creates in that Stripe account (test or live, whichever the
key belongs to) what the app needs: the Pro product with its monthly and annual price, the
customer portal and the webhook. Safe to run again: it updates what exists. Prices come
from billing/stripe.py; after changing them there, run this again. People who already pay
keep their old price.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from typing import Any

from sqlalchemy import select

from getmatics.billing import plans
from getmatics.billing import shopify as shopify_billing
from getmatics.billing.models import subscriptions
from getmatics.billing.stripe import (
    APP,
    CURRENCY,
    LOOKUP_KEYS,
    PRICES,
    StripeError,
    StripeGateway,
)
from getmatics.config import get_settings
from getmatics.db import system_session
from getmatics.integrations.shopify.gateway import ShopifyError, ShopifyRest, normalize_shop
from getmatics.logging_setup import configure_logging
from getmatics.tenancy.models import Organization, User, Workspace

PRODUCT = "getmatics_pro"
# "Software as a service (SaaS) - business use". Stripe's Managed Payments, on by default
# in some accounts, refuses to sell a product without an eligible tax code.
TAX_CODE = "txcd_10103001"
EVENTS = [
    "checkout.session.completed",
    "customer.subscription.created",
    "customer.subscription.updated",
    "customer.subscription.deleted",
]


async def setup(stripe: StripeGateway, say=print) -> None:
    base = stripe.settings.app_base_url.rstrip("/")
    site = (stripe.settings.site_base_url or base).rstrip("/")

    products = await stripe.get_all("products", ids=[PRODUCT])
    if not products:
        await stripe.post(
            "products",
            id=PRODUCT,
            name="getmatics Pro",
            description="Everything in getmatics, for one workspace.",
            tax_code=TAX_CODE,
            metadata=APP,
        )
    elif not products[0].get("tax_code"):  # one chosen in the Dashboard stays
        await stripe.post(f"products/{PRODUCT}", tax_code=TAX_CODE)
    existing = {
        p["lookup_key"]: p
        for p in await stripe.get_all("prices", active=True, lookup_keys=list(LOOKUP_KEYS.values()))
    }
    prices: dict[str, str] = {}
    for interval, amount in PRICES.items():
        old = existing.get(LOOKUP_KEYS[interval])
        if old and old["unit_amount"] == amount and old["currency"] == CURRENCY:
            prices[interval] = old["id"]
            if old.get("tax_behavior") == "unspecified":
                await stripe.post(f"prices/{old['id']}", tax_behavior="exclusive")
            continue
        new = await stripe.post(
            "prices",
            product=PRODUCT,
            currency=CURRENCY,
            unit_amount=amount,
            recurring={"interval": interval},
            # Tax, where it is charged, comes on top. Said here rather than left to the
            # account: changing to monthly at the end of a paid year needs it with tax on.
            tax_behavior="exclusive",
            lookup_key=LOOKUP_KEYS[interval],
            transfer_lookup_key=True,
            metadata=APP,
        )
        prices[interval] = new["id"]
    say(f"Prices ready: ${PRICES['month'] / 100:.2f} a month, ${PRICES['year'] / 100:.2f} a year.")

    portal: dict[str, Any] = {
        "business_profile": {
            "privacy_policy_url": f"{site}/privacy/",
            "terms_of_service_url": f"{site}/terms/",
        },
        "default_return_url": f"{base}/app/",
        "metadata": APP,
        "features": {
            "customer_update": {"enabled": True, "allowed_updates": ["email", "address", "tax_id"]},
            "invoice_history": {"enabled": True},
            "payment_method_update": {"enabled": True},
            "subscription_cancel": {"enabled": True, "mode": "at_period_end"},
            "subscription_update": {
                "enabled": True,
                "default_allowed_updates": ["price"],
                "products": [{"product": PRODUCT, "prices": list(prices.values())}],
                # To annual: pay now, less what is left of the month. To monthly: when
                # the paid year ends.
                "proration_behavior": "always_invoice",
                "schedule_at_period_end": {"conditions": [{"type": "shortening_interval"}]},
            },
        },
    }
    configs = await stripe.get_all("billing_portal/configurations", active=True)
    ours = [c for c in configs if (c.get("metadata") or {}).get("app") == APP["app"]]
    path = "billing_portal/configurations" + (f"/{ours[0]['id']}" if ours else "")
    await stripe.post(path, **portal)
    say("Customer portal ready.")

    url = f"{base}/billing/stripe/webhook"
    if not url.startswith("https://"):
        say("Webhook skipped: APP_BASE_URL is not https. Use: stripe listen --forward-to " + url)
        return
    hooks = [w for w in await stripe.get_all("webhook_endpoints") if w["url"] == url]
    if hooks:
        await stripe.post(f"webhook_endpoints/{hooks[0]['id']}", enabled_events=EVENTS)
        say(
            "Webhook already existed. Its signing secret is in the Stripe Dashboard under "
            "Developers > Webhooks (STRIPE_WEBHOOK_SECRET)."
        )
        return
    hook = await stripe.post(
        "webhook_endpoints",
        url=url,
        enabled_events=EVENTS,
        description="getmatics plans",
        metadata=APP,
    )
    say("Webhook ready. Put this line in deploy/prod/.env (keep it secret) and restart:")
    say(f"STRIPE_WEBHOOK_SECRET={hook['secret']}")


async def paying(say=print) -> None:
    c = subscriptions.c
    async with system_session() as s:
        rows = await s.execute(
            select(Workspace.name, User.email, subscriptions)
            .join(Workspace, Workspace.id == c.workspace_id)
            .join(Organization, Organization.id == Workspace.organization_id)
            .join(User, User.id == Organization.created_by)
            .where(plans.counts(), c.status.in_((*plans.PAID_STATUSES, "unpaid")))
            .order_by(c.provider, Workspace.name)
        )
        found = rows.mappings().all()
    for r in found:
        date = r["ends_at"] or r["period_end"]
        say(
            " | ".join(
                [
                    r["provider"].capitalize() + ("" if r["livemode"] else " (test)"),
                    r["name"],
                    r["email"],
                    {"month": "monthly", "year": "yearly"}.get(r["billing_interval"], "?"),
                    r["status"],
                    f"{'ends' if r['ends_at'] else 'renews'} {date:%Y-%m-%d}" if date else "",
                    r["shop_domain"] or "",
                ]
            )
        )
    say(f"{len(found)} paid plans.")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m getmatics.billing")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup")
    commands.add_parser("list")
    commands.add_parser("end-shopify").add_argument("store")
    args = parser.parse_args()
    configure_logging()
    settings = get_settings()
    if args.command == "list":
        asyncio.run(paying())
        return
    if args.command == "end-shopify":
        shop = normalize_shop(args.store) or sys.exit("Use the store's myshopify.com address.")
        try:
            n = asyncio.run(shopify_billing.end_now(ShopifyRest(settings), shop))
        except ShopifyError as exc:
            sys.exit(str(exc))
        print(f"Ended {n} plan(s) of {shop}.")
        return
    if not settings.stripe_secret_key.get_secret_value().strip():
        sys.exit("Set STRIPE_SECRET_KEY first.")
    print("Stripe " + ("LIVE mode (real payments)" if settings.stripe_livemode else "test mode"))
    try:
        asyncio.run(setup(StripeGateway(settings)))
    except StripeError as exc:
        sys.exit(f"{exc} The log line above says what Stripe answered.")


if __name__ == "__main__":
    main()
