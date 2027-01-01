"""Pro through Shopify: who is offered it, the charge, and what ends it."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select, update
from test_billing import FakeStripe, _row, _set_sub, _use
from test_shopify import SECRET, SHOP, _connect, _new_workspace, _store_id
from test_shopify import client as client  # noqa: PLC0414 - fixture
from test_shopify import shopify_settings as shopify_settings  # noqa: PLC0414 - fixture

from getmatics.billing import __main__ as cli
from getmatics.billing import plans, service
from getmatics.billing import shopify as billing
from getmatics.billing import stripe as stripe_module
from getmatics.billing.models import subscriptions
from getmatics.config import get_settings
from getmatics.db import system_session
from getmatics.integrations.shopify.gateway import ReconnectNeeded

NOW = datetime(2027, 3, 1, tzinfo=UTC)
OWNER = "owner@example.com"


@pytest.fixture
def cfg(monkeypatch):
    s = get_settings()

    def change(**values):
        for k, v in values.items():
            monkeypatch.setattr(s, k, v)

    secret = type(s.stripe_secret_key)
    change(
        billing_access="all",
        billing_starts_on=date(2026, 1, 1),
        stripe_secret_key=secret("sk_live_x"),
        stripe_webhook_secret=secret("whsec"),
        shopify_billing=True,
    )
    return change


class BillingShopify:
    """Shopify's side of the Billing API: one active plan per store."""

    def __init__(self, base):
        self.base, self.subs, self.sent, self.dead, self.refuse = base, {}, [], False, False

    def __getattr__(self, name):
        return getattr(self.base, name)

    async def graphql(self, shop, token, query, variables=None):
        if self.dead:
            raise ReconnectNeeded("gone")
        if query == billing.INSTALLED:
            active = [{"id": k} for k, v in self.subs.items() if v["status"] == "ACTIVE"]
            return {"currentAppInstallation": {"activeSubscriptions": active}}
        if query == billing.READ:
            return {"node": self.subs.get(variables["id"])}
        if query == billing.CREATE:
            if self.refuse:
                errors = [{"field": None, "message": "Managed Pricing Apps cannot use ..."}]
                return {"appSubscriptionCreate": {"userErrors": errors}}
            self.sent.append(variables)
            id_ = f"gid://shopify/AppSubscription/{uuid.uuid4().int % 10**9}"
            self.subs[id_] = {
                "id": id_,
                "status": "PENDING",
                "createdAt": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                "trialDays": variables["trialDays"],
                "currentPeriodEnd": None,
            }
            return {
                "appSubscriptionCreate": {
                    "userErrors": [],
                    "appSubscription": {"id": id_},
                    "confirmationUrl": f"https://{shop}/admin/charges/confirm",
                }
            }
        assert query == billing.CANCEL
        self.subs[variables["id"]]["status"] = "CANCELLED"
        return {"appSubscriptionCancel": {"userErrors": [], "appSubscription": {}}}

    def approve(self) -> str:
        for v in self.subs.values():
            if v["status"] == "ACTIVE":
                v["status"] = "CANCELLED"
        id_ = list(self.subs)[-1]
        self.subs[id_]["status"] = "ACTIVE"
        return id_


@pytest.fixture
def shopify():
    from test_shopify import FakeShopify

    return BillingShopify(FakeShopify())


async def _hook(client, topic, payload, shop=SHOP):
    body = json.dumps(payload).encode()
    mac = base64.b64encode(hmac.new(SECRET.encode(), body, hashlib.sha256).digest()).decode()
    return await client.post(
        "/integrations/shopify/webhooks",
        content=body,
        headers={
            "X-Shopify-Hmac-Sha256": mac,
            "X-Shopify-Topic": topic,
            "X-Shopify-Shop-Domain": shop,
        },
    )


def _update(id_, status):
    return {"app_subscription": {"admin_graphql_api_id": id_, "status": status}}


async def _shop(client, shopify) -> tuple[str, str, str]:
    """A workspace with its own connected store."""
    shop = f"s{uuid.uuid4().hex[:12]}.myshopify.com"
    ws = await _new_workspace(client)
    r = await _connect(client, shopify, ws, shop=shop)
    assert "shopify=connected" in r.headers["location"]
    return ws, f"/api/workspaces/{ws}/billing", shop


async def _buy(client, shopify, url, interval="month") -> str:
    r = await client.post(f"{url}/checkout", json={"interval": interval})
    assert r.status_code == 200, r.text
    id_ = shopify.approve()
    r = await client.post(f"{url}/refresh", json={})
    assert r.json()["plan"]["name"] == "pro", r.text
    return id_


async def _set(id_, **values):
    async with system_session() as s:
        await s.execute(
            update(subscriptions).where(subscriptions.c.subscription_id == id_).values(**values)
        )


# --- without a database -----------------------------------------------------------------


def test_store_owners_keep_everything_until_shopify_billing_is_on(cfg):
    cfg(shopify_billing=False, shopify_billing_test="tester@example.com")
    rows = [
        _row(store=True),
        _row(store=True, email="Tester@example.com"),
        _row(store=True, paid=True),
        _row(),
    ]
    out = plans.decide(rows, NOW.date())
    assert [out[r.id].name for r in rows] == ["included", "free", "pro", "free"]
    cfg(shopify_billing=True)
    assert plans.decide(rows, NOW.date())[rows[0].id].name == "free"


def test_paid_until_counts_from_the_first_payment():
    start = NOW - timedelta(days=45)
    assert billing.paid_until(start, "month", NOW) == start + timedelta(days=60)
    assert billing.paid_until(start, "year", NOW) == start + timedelta(days=365)
    assert billing.paid_until(NOW, "month", NOW) == NOW + timedelta(days=30)
    assert billing.paid_until(NOW + timedelta(days=9), "month", NOW) == NOW + timedelta(days=9)


def _before(**kw):
    return {
        "status": "active",
        "billing_interval": "month",
        "period_end": NOW + timedelta(days=10),
        "ends_at": None,
        **kw,
    }


def test_status_from_shopify():
    ends = NOW + timedelta(days=10)

    def status(shopify, **before):
        v = billing._values(_before(**before), {"status": shopify}, NOW)
        return v["status"], v["ends_at"]

    assert status("ACTIVE") == ("active", None)
    assert status("FROZEN") == ("unpaid", None)
    assert status("CANCELLED") == ("active", ends)
    # Renewed since we last looked: the paid time is the running period.
    stale = NOW - timedelta(days=5)
    assert status("CANCELLED", period_end=stale) == ("active", stale + timedelta(days=30))
    # Cancelled stays cancelled, unless Shopify still charges after the end.
    assert status("ACTIVE", ends_at=ends) == ("active", ends)
    assert status("ACTIVE", ends_at=NOW - timedelta(days=3)) == ("active", None)
    # Never approved or not paid: nothing is left to use.
    assert status("CANCELLED", status="incomplete", period_end=None)[0] == "canceled"
    assert status("DECLINED", status="incomplete")[0] == "canceled"
    assert status("CANCELLED", status="unpaid")[0] == "canceled"


# --- with a database ----------------------------------------------------------------------


@pytest.mark.usefixtures("database")
async def test_upgrade_change_and_cancel(cfg, client, shopify):
    ws, url, shop = await _shop(client, shopify)
    b = (await client.get(url)).json()
    assert b["plan"]["name"] == "free" and b["provider"] == "shopify"
    assert b["can_pay"] and not b["test_mode"] and b["store"] == shop
    assert not shopify.subs  # connecting a store never asks for money

    r = await client.post(f"{url}/checkout", json={"interval": "month"})
    assert r.json()["url"] == f"https://{shop}/admin/charges/confirm"
    (sent,) = shopify.sent
    price = sent["lineItems"][0]["plan"]["appRecurringPricingDetails"]
    assert price == {
        "price": {"amount": 19.99, "currencyCode": "USD"},
        "interval": "EVERY_30_DAYS",
    }
    assert sent["test"] is False and sent["trialDays"] == 0
    assert sent["returnUrl"].endswith("&billing=shopify") and ws in sent["returnUrl"]
    # Looked at the page and left: still free, and can try again.
    b = (await client.post(f"{url}/refresh", json={})).json()
    assert b["plan"]["name"] == "free" and b["subscription"] is None

    first = await _buy(client, shopify, url)
    b = (await client.get(url)).json()["subscription"]
    assert b["interval"] == "month" and b["ends_at"] is None
    assert (await client.post(f"{url}/checkout", json={"interval": "month"})).status_code == 409
    assert (await client.post(f"{url}/portal", json={"action": "cancel"})).status_code == 409
    # While it renews, the store and the workspace cannot be taken away from it.
    store = f"/api/workspaces/{ws}/shopify/stores/{await _store_id(ws)}"
    r = await client.delete(store)
    assert r.status_code == 409 and "Cancel the plan" in r.json()["detail"]
    assert (await client.post(f"/api/workspaces/{ws}/archive")).status_code == 409

    second = await _buy(client, shopify, url, "year")
    assert shopify.sent[-1]["lineItems"][0]["plan"]["appRecurringPricingDetails"] == {
        "price": {"amount": 179.88, "currencyCode": "USD"},
        "interval": "ANNUAL",
    }
    assert shopify.sent[-1]["trialDays"] == 0
    assert shopify.subs[first]["status"] == "CANCELLED"
    b = (await client.get(url)).json()["subscription"]
    assert b["interval"] == "year" and b["ends_at"] is None

    r = await client.post(f"{url}/cancel")
    assert r.status_code == 200 and shopify.subs[second]["status"] == "CANCELLED"
    sub = r.json()["subscription"]
    assert r.json()["plan"]["name"] == "pro" and sub["ends_at"] == sub["period_end"]
    # Changed their mind: a new plan that costs nothing until the paid year is over.
    await _buy(client, shopify, url, "month")
    assert shopify.sent[-1]["trialDays"] == 365
    b = (await client.get(url)).json()["subscription"]
    assert b["interval"] == "month" and b["ends_at"] is None
    assert b["period_end"][:10] >= sub["ends_at"][:10]

    # Cancelled for good: the end date alone brings Free back.
    await client.post(f"{url}/cancel")
    async with system_session() as s:
        ids = list(
            await s.scalars(
                select(subscriptions.c.subscription_id).where(
                    subscriptions.c.workspace_id == uuid.UUID(ws)
                )
            )
        )
    for id_ in ids:
        await _set(id_, ends_at=datetime.now(UTC) - timedelta(minutes=1))
    b = (await client.get(url)).json()
    assert b["plan"]["name"] == "free" and b["subscription"] is None
    assert (await client.delete(store)).status_code == 200
    # Without a store the workspace pays like any other.
    assert (await client.get(url)).json()["provider"] == "stripe"


@pytest.mark.usefixtures("database")
async def test_webhooks(cfg, client, shopify):
    ws, url, shop = await _shop(client, shopify)
    await client.post(f"{url}/checkout", json={"interval": "month"})
    id_ = shopify.approve()

    async def told(status):
        assert (
            await _hook(client, "app_subscriptions/update", _update(id_, status), shop)
        ).status_code == 200
        return (await client.get(url)).json()

    assert (await told("ACTIVE"))["plan"]["name"] == "pro"
    # What Shopify says now counts, not what an old webhook says.
    assert (await told("CANCELLED"))["subscription"]["ends_at"] is None
    shopify.subs[id_]["status"] = "FROZEN"
    b = await told("FROZEN")
    assert b["plan"]["name"] == "free" and b["subscription"]["status"] == "unpaid"
    shopify.subs[id_]["status"] = "ACTIVE"
    assert (await told("ACTIVE"))["plan"]["name"] == "pro"

    # The app is removed: the store can't be read any more, the paid time stays.
    shopify.dead = True
    assert (await _hook(client, "app/uninstalled", {}, shop)).status_code == 200
    b = (await client.get(url)).json()
    assert b["plan"]["name"] == "pro" and b["subscription"]["ends_at"]
    assert not b["can_pay"]
    ends = b["subscription"]["ends_at"]
    assert (await told("ACTIVE"))["subscription"]["ends_at"] == ends  # late webhook
    r = await client.post(f"{url}/checkout", json={"interval": "month"})
    assert r.status_code == 409 and "Connect your Shopify store again" in r.json()["detail"]
    # Installed again: a new charge has to be approved.
    shopify.dead = False
    shopify.subs[id_]["status"] = "CANCELLED"
    await _connect(client, shopify, ws, shop=shop)
    await _buy(client, shopify, url)
    assert shopify.sent[-1]["trialDays"] == 30
    # Unknown plans and other topics are accepted.
    r = await _hook(client, "app_subscriptions/update", _update("gid://x/1", "ACTIVE"), shop)
    assert r.status_code == 200


@pytest.mark.usefixtures("database")
async def test_stripe_customers_stay_on_stripe(cfg, client, shopify):
    ws = await _new_workspace(client)
    url = f"/api/workspaces/{ws}/billing"
    assert (await client.get(url)).json()["provider"] == "stripe"
    sub = await _set_sub(uuid.UUID(ws), livemode=True, billing_interval="year")
    shop = f"s{uuid.uuid4().hex[:12]}.myshopify.com"
    await _connect(client, shopify, ws, shop=shop)
    b = (await client.get(url)).json()
    assert b["plan"]["name"] == "pro" and b["provider"] == "stripe"
    assert (await client.post(f"{url}/checkout", json={"interval": "year"})).status_code == 409
    assert (await client.post(f"{url}/cancel")).status_code == 409
    assert not shopify.subs
    # When that plan is over, the store decides.
    await _set(sub, status="canceled")
    b = (await client.get(url)).json()
    assert b["plan"]["name"] == "free" and b["provider"] == "shopify"


@pytest.mark.usefixtures("database")
async def test_open_stripe_page_is_closed_first(cfg, client, shopify):
    fake = FakeStripe()
    for interval, key in stripe_module.LOOKUP_KEYS.items():
        fake.add("prices", f"price_{interval}", lookup_key=key)
    _use(client, fake)
    ws = await _new_workspace(client)
    url = f"/api/workspaces/{ws}/billing"
    r = await client.post(f"{url}/checkout", json={"interval": "month"})
    assert r.status_code == 200, r.text
    await _connect(client, shopify, ws, shop=f"s{uuid.uuid4().hex[:12]}.myshopify.com")
    await _buy(client, shopify, url)
    (page,) = [v for k, v in fake.objects.items() if k.startswith("checkout/")]
    assert page["status"] == "expired"


@pytest.mark.usefixtures("database")
async def test_test_charges_count_only_for_testers(cfg, client, shopify):
    cfg(shopify_billing=False, shopify_billing_test=OWNER)
    ws, url, _ = await _shop(client, shopify)
    assert (await client.get(url)).json()["test_mode"]
    await _buy(client, shopify, url)
    assert shopify.sent[-1]["test"] is True
    cfg(shopify_billing_test="")
    assert (await client.get(url)).json()["plan"]["name"] == "included"
    cfg(shopify_billing=True)
    assert (await client.get(url)).json()["plan"]["name"] == "free"
    # A store with its own single-store app is not an App Store customer.
    cfg(shopify_client_id="another-app")
    assert (await client.get(url)).json()["provider"] == "stripe"


@pytest.mark.usefixtures("database")
async def test_refusals(cfg, client, shopify):
    ws, url, shop = await _shop(client, shopify)
    shopify.refuse = True
    r = await client.post(f"{url}/checkout", json={"interval": "month"})
    assert r.status_code == 502 and "Managed" not in r.text
    shopify.refuse = False
    await _buy(client, shopify, url)
    # Another person's workspace with the same store: Shopify has one plan per store.
    other = await _new_workspace(client)
    await _connect(client, shopify, other, shop=shop)
    r = await client.post(f"/api/workspaces/{other}/billing/checkout", json={"interval": "year"})
    assert r.status_code == 409 and "another workspace" in r.json()["detail"]
    assert (await client.post(f"{url}/cancel")).status_code == 404  # not theirs


@pytest.mark.usefixtures("database")
async def test_daily_check_list_and_refund(cfg, client, shopify):
    ws, url, shop = await _shop(client, shopify)
    id_ = await _buy(client, shopify, url, "year")
    shopify.subs[id_]["status"] = "CANCELLED"  # and the webhook got lost
    await _set(id_, updated_at=datetime.now(UTC) - timedelta(days=2))
    assert await billing.refresh_due(shopify) >= 1
    assert (await service.current(uuid.UUID(ws)))["ends_at"]
    said = []
    await cli.paying(said.append)
    (line,) = [x for x in said if shop in x]
    assert line.startswith("Shopify | ") and OWNER in line and "yearly | active | ends" in line
    assert await billing.end_now(shopify, shop) == 1
    assert (await client.get(url)).json()["plan"]["name"] == "free"
