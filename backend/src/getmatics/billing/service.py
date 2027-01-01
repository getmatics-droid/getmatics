"""Our copy of the subscriptions, and the Stripe pages people are sent to. Plans paid
through Shopify are in billing/shopify.py.

One Stripe customer per organization, one subscription per workspace. A subscription
belongs to us when its metadata has app=getmatics and a workspace_id. Every change is
read back from Stripe rather than taken from the event, so late, repeated or reordered
webhooks always end at the current state.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics import audit
from getmatics.billing import credits, plans
from getmatics.billing.models import billing_customers, subscriptions
from getmatics.billing.stripe import APP, StripeGateway
from getmatics.config import get_settings
from getmatics.db import system_session
from getmatics.tenancy.models import Organization, User, Workspace

log = logging.getLogger(__name__)

# A subscription in one of these is over (or never started); any other still exists in
# Stripe, so a second one must not be bought for the same workspace.
ENDED = ("canceled", "incomplete", "incomplete_expired")


async def lock(s: AsyncSession, key: str) -> None:
    await s.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": key})


def _time(value: int | None) -> datetime | None:
    return datetime.fromtimestamp(value, UTC) if value else None


async def current(workspace_id: uuid.UUID) -> dict[str, Any] | None:
    """The workspace's subscription, if it has one that has not ended."""
    c = subscriptions.c
    async with system_session() as s:
        row = await s.execute(
            select(subscriptions)
            .join(Workspace, Workspace.id == c.workspace_id)
            .join(Organization, Organization.id == Workspace.organization_id)
            .join(User, User.id == Organization.created_by)
            .where(c.workspace_id == workspace_id, plans.counts(), c.status.not_in(ENDED))
            # One that renews first: a replaced Shopify plan is kept until its end date.
            .order_by(
                (c.status == "active").desc(),
                c.ends_at.is_(None).desc(),
                c.period_end.desc().nulls_last(),
            )
            .limit(1)
        )
        found = row.mappings().first()
    return dict(found) if found else None


def _workspace_of(sub: dict[str, Any]) -> uuid.UUID | None:
    meta = sub.get("metadata") or {}
    if meta.get("app") != APP["app"]:
        return None
    try:
        return uuid.UUID(meta.get("workspace_id") or "")
    except ValueError:
        return None


async def save(
    s: AsyncSession,
    subscription_id: str,
    workspace_id: uuid.UUID,
    *,
    livemode: bool,
    provider: str = "stripe",
    shop_domain: str | None = None,
    **values: Any,
) -> None:
    """Store status, billing_interval, period_end and ends_at if they changed. Stripe's
    status names are used for Shopify too, see billing/shopify.py."""
    c = subscriptions.c
    before = (
        (await s.execute(select(subscriptions).where(c.subscription_id == subscription_id)))
        .mappings()
        .first()
    )
    if before is not None and all(before[k] == v for k, v in values.items()):
        return
    await s.execute(
        insert(subscriptions)
        .values(
            subscription_id=subscription_id,
            workspace_id=workspace_id,
            livemode=livemode,
            provider=provider,
            shop_domain=shop_domain,
            **values,
        )
        .on_conflict_do_update(
            index_elements=[c.subscription_id], set_={**values, "updated_at": func.now()}
        )
    )
    ends_at = values["ends_at"]
    await audit.record(
        s,
        "billing.subscription_changed",
        actor=None,
        workspace_id=workspace_id,
        details={
            "provider": provider,
            "status": values["status"],
            "interval": values["billing_interval"],
            "ends_at": ends_at.isoformat() if ends_at else None,
        },
    )
    # A Shopify test charge is no purchase. Stripe's test mode is a whole test setup.
    if values["status"] == "active" and (livemode or provider == "stripe"):
        await credits.reward(s, workspace_id)


async def refresh(stripe: StripeGateway, subscription_id: str) -> uuid.UUID | None:
    """Copy one subscription from Stripe. Returns its workspace, None if it isn't ours."""
    async with system_session() as s:
        await lock(s, subscription_id)  # a slower, older read must not win
        sub = await stripe.get(f"subscriptions/{subscription_id}")
        workspace_id = _workspace_of(sub)
        if workspace_id is None:
            return None
        if await s.get(Workspace, workspace_id) is None:
            log.error("subscription for a missing workspace", extra={"subscription": sub["id"]})
            return None
        item = (sub.get("items") or {}).get("data", [{}])[0]
        period_end = _time(item.get("current_period_end"))
        ends_at = _time(sub.get("cancel_at"))
        if ends_at is None and sub.get("cancel_at_period_end"):
            ends_at = period_end
        await save(
            s,
            sub["id"],
            workspace_id,
            livemode=sub["livemode"],
            status=sub["status"],
            billing_interval=((item.get("price") or {}).get("recurring") or {}).get("interval"),
            period_end=period_end,
            ends_at=ends_at,
        )
    return workspace_id


async def _customer_id(s: AsyncSession, organization_id: uuid.UUID) -> str | None:
    c = billing_customers.c
    return await s.scalar(
        select(c.stripe_customer_id).where(
            c.organization_id == organization_id, c.livemode.is_(get_settings().stripe_livemode)
        )
    )


async def customer(stripe: StripeGateway, organization_id: uuid.UUID, name: str, email: str) -> str:
    """The organization's Stripe customer, created on first use, and again if it was deleted
    in Stripe (the Dashboard, or a data deletion request to Stripe's Managed Payments)."""
    async with system_session() as s:
        await lock(s, f"billing-customer:{organization_id}")
        found = await _customer_id(s, organization_id)
        if found and not (await stripe.get(f"customers/{found}")).get("deleted"):
            return found
        created = await stripe.post(
            "customers",
            name=name,
            email=email,
            metadata={**APP, "organization_id": organization_id},
        )
        c = billing_customers.c
        await s.execute(
            insert(billing_customers)
            .values(
                organization_id=organization_id,
                livemode=get_settings().stripe_livemode,
                stripe_customer_id=created["id"],
            )
            .on_conflict_do_update(
                index_elements=[c.organization_id, c.livemode],
                set_={"stripe_customer_id": created["id"]},
            )
        )
        return created["id"]


def billing_page(workspace_id: uuid.UUID, extra: str = "") -> str:
    base = get_settings().app_base_url.rstrip("/")
    return f"{base}/app/workspace/?id={workspace_id}&tab=settings&section=billing{extra}"


class AlreadySubscribed(Exception):
    pass


async def close_checkouts(stripe: StripeGateway, workspace_id: uuid.UUID, customer_id: str) -> None:
    """Before offering a way to pay: finds a payment the app missed, and closes payment
    pages that are still open, so a workspace is never paid for twice."""
    # A payment may have gone through a moment ago in another tab, before its webhook.
    for sub in await stripe.get_all("subscriptions", customer=customer_id):
        if _workspace_of(sub) == workspace_id and sub["status"] not in ENDED:
            await refresh(stripe, sub["id"])
            raise AlreadySubscribed
    for old in await stripe.get_all("checkout/sessions", customer=customer_id, status="open"):
        if (old.get("metadata") or {}).get("workspace_id") == str(workspace_id):
            await stripe.post(f"checkout/sessions/{old['id']}/expire")


async def existing_customer(organization_id: uuid.UUID) -> str | None:
    async with system_session() as s:
        return await _customer_id(s, organization_id)


async def checkout_url(
    stripe: StripeGateway, workspace: Workspace, interval: str, customer_id: str
) -> str:
    """A Stripe Checkout page for one workspace's Pro plan."""
    ws = str(workspace.id)
    await close_checkouts(stripe, workspace.id, customer_id)
    meta = {**APP, "workspace_id": ws}
    # Works with Stripe's Managed Payments on or off; the account's own setting decides.
    # On, Stripe refuses parameters it controls: tax, payment methods, customer_update,
    # invoice settings. https://docs.stripe.com/payments/managed-payments/update-checkout
    session = await stripe.post(
        "checkout/sessions",
        mode="subscription",
        customer=customer_id,
        client_reference_id=ws,
        line_items=[{"price": (await stripe.price_ids())[interval], "quantity": 1}],
        metadata=meta,
        subscription_data={
            "metadata": meta,
            # Shown on invoices and in Stripe's pages, so agencies can tell clients apart.
            "description": f"getmatics Pro: {workspace.name}"[:500],
        },
        success_url=billing_page(workspace.id, "&checkout={CHECKOUT_SESSION_ID}"),
        cancel_url=billing_page(workspace.id),
    )
    return session["url"]


async def confirm_checkout(stripe: StripeGateway, workspace_id: uuid.UUID, session_id: str) -> None:
    """Back from Checkout: don't wait for the webhook to show the new plan."""
    session = await stripe.get(f"checkout/sessions/{session_id}")
    if (session.get("metadata") or {}).get("workspace_id") != str(workspace_id):
        return
    if session.get("subscription"):
        await refresh(stripe, session["subscription"])


async def portal_url(
    stripe: StripeGateway,
    workspace_id: uuid.UUID,
    organization_id: uuid.UUID,
    subscription_id: str,
    action: str,
) -> str:
    """A Stripe page to cancel, change how often to pay, or manage cards and invoices."""
    async with system_session() as s:
        customer_id = await _customer_id(s, organization_id)
    back = billing_page(workspace_id, "&billing=updated")
    flow: dict[str, Any] | None = None
    if action == "cancel":
        flow = {
            "type": "subscription_cancel",
            "subscription_cancel": {"subscription": subscription_id},
        }
    elif action in ("month", "year"):
        sub = await stripe.get(f"subscriptions/{subscription_id}")
        item = {
            "id": sub["items"]["data"][0]["id"],
            "price": (await stripe.price_ids())[action],
            "quantity": 1,
        }
        flow = {
            "type": "subscription_update_confirm",
            "subscription_update_confirm": {"subscription": subscription_id, "items": [item]},
        }
    elif action == "card":
        flow = {"type": "payment_method_update"}
    if flow:
        flow["after_completion"] = {"type": "redirect", "redirect": {"return_url": back}}
    session = await stripe.post(
        "billing_portal/sessions",
        customer=customer_id,
        configuration=await stripe.portal_configuration(),
        return_url=back,
        flow_data=flow,
    )
    return session["url"]
