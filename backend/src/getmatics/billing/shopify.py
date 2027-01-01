"""Pro paid through Shopify, for workspaces that connected a store before paying.

Shopify's App Store requirement 1.2 asks for its own billing there. The Billing API is
used rather than Shopify App Pricing, whose plan page belongs to the store and not to us:
here a charge exists only after someone presses Upgrade in a workspace, so a workspace
that already pays through Stripe is never offered a second one.

Statuses are kept under Stripe's names, so the rest of billing needs no second set:

  PENDING  incomplete   waiting for the owner to approve it on Shopify's page
  ACTIVE   active
  FROZEN   unpaid       the store has not paid its Shopify bill
  CANCELLED active with ends_at: Shopify stops at once (also when the app is removed), but
           the time already paid for stays Pro
  others   canceled

A cancelled plan cannot be resumed at Shopify. Buying again before ends_at starts a new
one whose first payment waits until then (trialDays).
"""

from __future__ import annotations

import logging
import math
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update

from getmatics.billing import plans, service
from getmatics.billing.models import subscriptions
from getmatics.billing.stripe import CURRENCY, PRICES
from getmatics.config import get_settings
from getmatics.db import system_session
from getmatics.integrations.models import Integration, IntegrationCredential, IntegrationStatus
from getmatics.integrations.shopify.gateway import ReconnectNeeded, ShopifyError, ShopifyGateway
from getmatics.integrations.shopify.models import ShopifyStore
from getmatics.integrations.shopify.sync import access_token
from getmatics.tenancy.models import Organization, User, Workspace

log = logging.getLogger(__name__)

INTERVALS = {"month": "EVERY_30_DAYS", "year": "ANNUAL"}
DAYS = {"month": 30, "year": 365}
RECHECK_EVERY = timedelta(days=1)

CREATE = """
mutation($name: String!, $returnUrl: URL!, $test: Boolean, $trialDays: Int,
         $lineItems: [AppSubscriptionLineItemInput!]!) {
  appSubscriptionCreate(name: $name, returnUrl: $returnUrl, test: $test,
                        trialDays: $trialDays, lineItems: $lineItems) {
    userErrors { field message }
    appSubscription { id }
    confirmationUrl
  }
}
"""
CANCEL = """
mutation($id: ID!) {
  appSubscriptionCancel(id: $id, prorate: false) {
    userErrors { field message }
    appSubscription { id status }
  }
}
"""
READ = """
query($id: ID!) {
  node(id: $id) {
    ... on AppSubscription { id status createdAt trialDays currentPeriodEnd }
  }
}
"""
INSTALLED = "{ currentAppInstallation { activeSubscriptions { id } } }"


class NotPossible(Exception):
    """``str(exc)`` is safe to show."""


@dataclass(frozen=True)
class Offer:
    """How a workspace with a store pays."""

    store: ShopifyStore
    ready: bool  # the store's connection works
    test: bool  # this account's charges are test charges


async def offer(workspace_id: uuid.UUID, shop: str | None = None) -> Offer | None:
    """None: the workspace has no store that came through our Shopify app."""
    async with system_session() as s:
        stmt = (
            select(ShopifyStore, Integration.status, User.email)
            .join(Integration, Integration.id == ShopifyStore.integration_id)
            .join(Organization, Organization.id == ShopifyStore.organization_id)
            .join(User, User.id == Organization.created_by)
            .where(ShopifyStore.workspace_id == workspace_id, plans.through_shopify())
            .order_by(
                (Integration.status == IntegrationStatus.CONNECTED).desc(),
                ShopifyStore.created_at,
            )
        )
        if shop:
            stmt = stmt.where(ShopifyStore.shop_domain == shop)
        found = (await s.execute(stmt.limit(1))).first()
    if found is None:
        return None
    store, status, email = found
    ready = status == IntegrationStatus.CONNECTED
    return Offer(store, ready, get_settings().shopify_billing_tests(email))


async def _token(gateway: ShopifyGateway, store: ShopifyStore) -> str:
    async with system_session() as s:
        credential = await s.get(IntegrationCredential, store.integration_id)
    if credential is None:
        raise ReconnectNeeded("The store was disconnected. Connect it again.")
    return await access_token(gateway, store, credential)


async def _mutate(gateway, store, query: str, name: str, variables: dict) -> dict[str, Any]:
    data = await gateway.graphql(store.shop_domain, await _token(gateway, store), query, variables)
    result = data.get(name) or {}
    if errors := result.get("userErrors"):
        # For example "Managed Pricing Apps cannot use the Billing API": the app's pricing
        # method in the Partner Dashboard must be manual pricing (docs/billing.md).
        log.error("shopify refused a charge", extra={"operation": name, "errors": str(errors)})
        raise ShopifyError("Shopify could not complete this. Try again later.")
    return result


# --- reading the state back ------------------------------------------------------------


def _ts(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def paid_until(start: datetime, interval: str, now: datetime) -> datetime:
    """The end of the running period, counted from the first or any later payment. Shopify
    sends nothing on renewals, so a stored date may be some periods old."""
    step = timedelta(days=DAYS[interval])
    return start if start > now else start + step * (math.floor((now - start) / step) + 1)


def _values(before: dict[str, Any], sub: dict[str, Any], now: datetime) -> dict[str, Any]:
    """What to store. ``sub`` needs a status; the rest is there when Shopify was read."""
    status, interval = sub["status"], before["billing_interval"]
    # The payment date does not move when a plan is approved late or renews.
    start = before["period_end"]
    if sub.get("createdAt"):
        start = _ts(sub["createdAt"]) + timedelta(days=sub.get("trialDays") or 0)
    end = _ts(sub.get("currentPeriodEnd")) or paid_until(start or now, interval, now)
    out = {"status": "canceled", "billing_interval": interval, "period_end": end, "ends_at": None}
    ends_at = before["ends_at"]
    if status == "ACTIVE":
        # Once cancelled it stays so, whatever Shopify calls it until the period is over.
        # Still active long after that: it does renew.
        keep = ends_at and ends_at > now - timedelta(days=1)
        return {**out, "status": "active", "ends_at": ends_at if keep else None}
    if status == "PENDING":
        return {**out, "status": "incomplete", "period_end": None}
    if status == "FROZEN":
        return {**out, "status": "unpaid"}
    if status == "CANCELLED" and before["status"] == "active":
        if ends_at is None:
            ends_at = paid_until(before["period_end"] or start or now, interval, now)
        if ends_at > now:
            return {**out, "status": "active", "period_end": ends_at, "ends_at": ends_at}
    return {**out, "period_end": before["period_end"], "ends_at": ends_at}


async def _row(s, subscription_id: str) -> dict[str, Any] | None:
    c = subscriptions.c
    row = await s.execute(
        select(subscriptions).where(c.subscription_id == subscription_id, c.provider == "shopify")
    )
    found = row.mappings().first()
    return dict(found) if found else None


async def _store(s, row: dict[str, Any]) -> ShopifyStore | None:
    return await s.scalar(
        select(ShopifyStore).where(
            ShopifyStore.workspace_id == row["workspace_id"],
            ShopifyStore.shop_domain == row["shop_domain"],
        )
    )


async def _save(s, row: dict[str, Any], values: dict[str, Any]) -> None:
    await service.save(
        s,
        row["subscription_id"],
        row["workspace_id"],
        livemode=row["livemode"],
        provider="shopify",
        shop_domain=row["shop_domain"],
        **values,
    )


async def refresh(gateway: ShopifyGateway, subscription_id: str, told: str | None = None) -> None:
    """Copy one subscription from Shopify. ``told`` is the status a signed webhook gave. It
    is used only when the store can no longer be read (the app was removed), and then
    only to end a plan or start one, so late or repeated webhooks change nothing."""
    async with system_session() as s:
        await service.lock(s, subscription_id)
        row = await _row(s, subscription_id)
        if row is None:
            return
        store = await _store(s, row)
        sub: dict[str, Any] | None = None
        try:
            if store is None:
                raise ReconnectNeeded("The store is gone.")
            token = await _token(gateway, store)
            data = await gateway.graphql(store.shop_domain, token, READ, {"id": subscription_id})
            sub = data.get("node")
        except ReconnectNeeded:
            pass
        if not (sub or {}).get("status"):
            if told is None or (told == "ACTIVE" and row["status"] != "incomplete"):
                return
            sub = {"status": told}
        await _save(s, row, _values(row, sub, datetime.now(UTC)))


async def _ids(*where: Any, limit: int = 50) -> list[str]:
    c = subscriptions.c
    async with system_session() as s:
        stmt = select(c.subscription_id).where(
            c.provider == "shopify", c.status != "canceled", *where
        )
        return list(await s.scalars(stmt.order_by(c.updated_at).limit(limit)))


async def refresh_workspace(gateway: ShopifyGateway, workspace_id: uuid.UUID) -> None:
    for subscription_id in await _ids(subscriptions.c.workspace_id == workspace_id):
        await refresh(gateway, subscription_id)


async def refresh_due(gateway: ShopifyGateway) -> int:
    """Every plan is read again once a day, in case a webhook never arrived."""
    c = subscriptions.c
    due = await _ids(c.updated_at < datetime.now(UTC) - RECHECK_EVERY, limit=20)
    for subscription_id in due:
        try:
            await refresh(gateway, subscription_id)
        except Exception:  # noqa: BLE001 - one store's failure must not stop the others
            log.exception("shopify plan check failed", extra={"subscription": subscription_id})
        async with system_session() as s:
            await s.execute(
                update(subscriptions)
                .where(c.subscription_id == subscription_id)
                .values(updated_at=datetime.now(UTC))
            )
    return len(due)


async def handle_webhook(gateway: ShopifyGateway, topic: str, shop: str, payload: dict) -> None:
    """app_subscriptions/update and app/uninstalled, already checked to be Shopify's."""
    if topic == "app_subscriptions/update":
        sub = payload.get("app_subscription") or {}
        if sub.get("admin_graphql_api_id") and sub.get("status"):
            await refresh(gateway, sub["admin_graphql_api_id"], str(sub["status"]).upper())
    elif topic == "app/uninstalled":
        for subscription_id in await _ids(subscriptions.c.shop_domain == shop):
            await refresh(gateway, subscription_id, "CANCELLED")


# --- buying, changing and cancelling ------------------------------------------------------


async def checkout_url(gateway: ShopifyGateway, workspace: Workspace, interval: str) -> str:
    """Shopify's page where the store owner approves Pro. Also changes how often it is
    paid: Shopify replaces the old plan when the new one is approved."""
    await refresh_workspace(gateway, workspace.id)
    now = datetime.now(UTC)
    current = await service.current(workspace.id)
    if current and (
        current["provider"] != "shopify"
        or current["status"] != "active"
        or (current["ends_at"] is None and current["billing_interval"] == interval)
    ):
        raise service.AlreadySubscribed
    # A plan that renews stays with its store. Otherwise any connected store will do.
    renews = current is not None and current["ends_at"] is None
    found = await offer(workspace.id, current["shop_domain"] if renews else None)
    if found is None or not found.ready:
        raise NotPossible("Connect your Shopify store again in Integrations, then upgrade.")
    store = found.store
    c = subscriptions.c
    async with system_session() as s:
        await service.lock(s, f"shopify-billing:{store.shop_domain}")
        # One plan per store at Shopify: a second one would silently end the first.
        data = await gateway.graphql(store.shop_domain, await _token(gateway, store), INSTALLED)
        active = (data.get("currentAppInstallation") or {}).get("activeSubscriptions") or []
        if await s.scalar(
            select(c.subscription_id).where(
                c.subscription_id.in_([x["id"] for x in active]),
                c.workspace_id != workspace.id,
                c.ends_at.is_(None),
            )
        ):
            raise NotPossible("This store already pays for getmatics Pro in another workspace.")
        # Time that is already paid for is not charged again.
        left = current["ends_at"] - now if current and current["ends_at"] else timedelta(0)
        result = await _mutate(
            gateway,
            store,
            CREATE,
            "appSubscriptionCreate",
            {
                "name": "getmatics Pro" + (" (yearly)" if interval == "year" else ""),
                "returnUrl": service.billing_page(workspace.id, "&billing=shopify"),
                "test": found.test,
                "trialDays": math.ceil(left / timedelta(days=1)),
                "lineItems": [
                    {
                        "plan": {
                            "appRecurringPricingDetails": {
                                "price": {
                                    "amount": PRICES[interval] / 100,
                                    "currencyCode": CURRENCY.upper(),
                                },
                                "interval": INTERVALS[interval],
                            }
                        }
                    }
                ],
            },
        )
        await service.save(
            s,
            result["appSubscription"]["id"],
            workspace.id,
            livemode=not found.test,
            provider="shopify",
            shop_domain=store.shop_domain,
            status="incomplete",
            billing_interval=interval,
            period_end=None,
            ends_at=None,
        )
    return result["confirmationUrl"]


async def cancel(gateway: ShopifyGateway, subscription_id: str) -> None:
    """Stop renewing. Pro stays until the paid time ends."""
    await refresh(gateway, subscription_id)
    async with system_session() as s:
        await service.lock(s, subscription_id)
        row = await _row(s, subscription_id)
        if row is None or row["status"] != "active" or row["ends_at"]:
            return
        store = await _store(s, row)
        if store is None:
            raise ShopifyError("The store is not connected any more.")
        await _mutate(gateway, store, CANCEL, "appSubscriptionCancel", {"id": subscription_id})
        await _save(s, row, _values(row, {"status": "CANCELLED"}, datetime.now(UTC)))


async def end_now(gateway: ShopifyGateway, shop: str) -> int:
    """After a refund in the Partner Dashboard: cancel and take Pro away today."""
    ids = await _ids(subscriptions.c.shop_domain == shop)
    for subscription_id in ids:
        await cancel(gateway, subscription_id)
        async with system_session() as s:
            row = await _row(s, subscription_id)
            now = datetime.now(UTC)
            await _save(
                s,
                row,
                {
                    "status": "canceled",
                    "billing_interval": row["billing_interval"],
                    "period_end": now,
                    "ends_at": now,
                },
            )
    return len(ids)
