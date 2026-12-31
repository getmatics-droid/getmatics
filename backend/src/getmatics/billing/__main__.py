"""One-time Stripe setup: python -m getmatics.billing setup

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

from getmatics.billing.stripe import (
    APP,
    CURRENCY,
    LOOKUP_KEYS,
    PRICES,
    StripeError,
    StripeGateway,
)
from getmatics.config import get_settings
from getmatics.logging_setup import configure_logging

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


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m getmatics.billing")
    parser.add_argument("command", choices=["setup"])
    parser.parse_args()
    configure_logging()
    settings = get_settings()
    if not settings.stripe_secret_key.get_secret_value().strip():
        sys.exit("Set STRIPE_SECRET_KEY first.")
    print("Stripe " + ("LIVE mode (real payments)" if settings.stripe_livemode else "test mode"))
    try:
        asyncio.run(setup(StripeGateway(settings)))
    except StripeError as exc:
        sys.exit(f"{exc} The log line above says what Stripe answered.")


if __name__ == "__main__":
    main()
