"""Shopify: OAuth connect (HMAC, state, scopes), the bulk-export sync state machine,
sales figures (net sales, new vs returning, product cost, total ROAS), webhooks and
tenant isolation, with a fake Shopify in place of the real one."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import pytest
from sqlalchemy import select, text
from test_api import FakeIdP, sign_in

from getmatics.app_service.main import create_app
from getmatics.config import get_settings
from getmatics.db import system_session, tenant_session
from getmatics.integrations.models import Integration, IntegrationCredential, IntegrationStatus
from getmatics.integrations.shopify import models as m
from getmatics.integrations.shopify import sync
from getmatics.integrations.shopify.gateway import (
    AppKeys,
    BulkStatus,
    ShopifyRest,
    ShopInfo,
    Token,
    normalize_shop,
    parse_store_apps,
    verify_hmac,
)
from getmatics.metrics import sales

SHOP = "test-store.myshopify.com"
CLIENT_ID = "test-shopify-client"
SECRET = "test-shopify-secret"


@pytest.fixture(autouse=True)
def shopify_settings(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "shopify_store_apps", type(s.shopify_store_apps)(""))
    monkeypatch.setattr(s, "shopify_client_id", CLIENT_ID)
    monkeypatch.setattr(s, "shopify_client_secret", type(s.shopify_client_secret)(SECRET))


def _sign(params: dict[str, str], secret: str = SECRET) -> dict[str, str]:
    msg = "&".join(f"{k}={v}" for k, v in sorted(params.items()))
    return {**params, "hmac": hmac.new(secret.encode(), msg.encode(), hashlib.sha256).hexdigest()}


# --- helpers without a database -----------------------------------------------------


def test_normalize_shop():
    assert normalize_shop("My-Store") == "my-store.myshopify.com"
    assert normalize_shop("https://admin.shopify.com/store/ab12cd-3x/settings") == (
        "ab12cd-3x.myshopify.com"
    )
    assert normalize_shop("admin.shopify.com/store/ab12cd-3x?x=1") == "ab12cd-3x.myshopify.com"
    assert normalize_shop("https://my-store.myshopify.com/admin") == "my-store.myshopify.com"
    assert normalize_shop("evil.com") is None
    assert normalize_shop("a.myshopify.com.evil.com") is None
    assert normalize_shop("") is None


def test_store_apps_and_hmac():
    apps = parse_store_apps("one.myshopify.com=id1:sec1, bad, two=id2:sec2")
    assert apps == {
        "one.myshopify.com": AppKeys("id1", "sec1"),
        "two.myshopify.com": AppKeys("id2", "sec2"),
    }
    signed = _sign({"shop": SHOP, "code": "abc", "timestamp": "1"})
    assert verify_hmac(signed, SECRET)
    assert not verify_hmac({**signed, "code": "other"}, SECRET)
    assert not verify_hmac(signed, "wrong")


def test_token_round_trip_and_refresh_window():
    now = datetime.now(UTC)
    t = Token("a", frozenset({"read_orders"}), now + timedelta(minutes=3), "r", now)
    assert Token.from_json(t.to_json()) == t
    assert t.needs_refresh(now)
    assert not Token("a", frozenset()).needs_refresh(now)  # non-expiring


async def test_rest_token_exchange_asks_for_expiring_token():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "access_token": "shpat",
                "scope": "read_orders,read_products",
                "expires_in": 3600,
                "refresh_token": "shprt",
                "refresh_token_expires_in": 7776000,
            },
        )

    rest = ShopifyRest(get_settings(), httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    token = await rest.exchange_code(SHOP, AppKeys(CLIENT_ID, SECRET), "code1")
    body = parse_qs(seen[0].content.decode())
    assert seen[0].url == f"https://{SHOP}/admin/oauth/access_token"
    assert body["expiring"] == ["1"] and body["code"] == ["code1"]
    assert token.refresh_token == "shprt" and token.expires_at is not None
    assert token.scopes == {"read_orders", "read_products"}
    url = rest.authorization_url(SHOP, AppKeys(CLIENT_ID, SECRET), "n1")
    q = parse_qs(urlparse(url).query)
    assert url.startswith(f"https://{SHOP}/admin/oauth/authorize?")
    assert q["redirect_uri"] == ["http://testserver/integrations/shopify/callback"]
    assert "read_all_orders" in q["scope"][0] and "read_customers" in q["scope"][0]


def _order(
    n: int,
    day: str,
    subtotal: str,
    discounts: str = "0",
    customer: int | None = 1,
    refunds=(),
    test=False,
    cancelled=None,
    utm=None,
) -> dict:
    return {
        "id": f"gid://shopify/Order/{n}",
        "name": f"#{1000 + n}",
        "createdAt": f"{day}T10:00:00Z",
        "processedAt": f"{day}T10:00:00Z",
        "updatedAt": f"{day}T11:00:00Z",
        "cancelledAt": cancelled,
        "test": test,
        "displayFinancialStatus": "PAID",
        "sourceName": "web",
        "subtotalPriceSet": {"shopMoney": {"amount": subtotal}},
        "totalDiscountsSet": {"shopMoney": {"amount": discounts}},
        "totalShippingPriceSet": {"shopMoney": {"amount": "5.0"}},
        "totalTaxSet": {"shopMoney": {"amount": "1.0"}},
        "totalPriceSet": {"shopMoney": {"amount": subtotal}},
        "totalRefundedSet": {"shopMoney": {"amount": "0"}},
        "customer": {"id": f"gid://shopify/Customer/{customer}"} if customer else None,
        "customerJourneySummary": {
            "lastVisit": {"source": "google", "utmParameters": utm} if utm else None
        },
        "refunds": [
            {
                "id": f"gid://shopify/Refund/{n}{i}",
                "createdAt": f"{d}T12:00:00Z",
                "totalRefundedSet": {"shopMoney": {"amount": a}},
            }
            for i, (d, a) in enumerate(refunds)
        ],
    }


def _line(n: int, order: int, variant: int, qty: int, gross: str, net: str) -> dict:
    return {
        "id": f"gid://shopify/LineItem/{n}",
        "name": f"Product {variant}",
        "sku": f"SKU{variant}",
        "quantity": qty,
        "product": {"id": f"gid://shopify/Product/{variant}"},
        "variant": {"id": f"gid://shopify/ProductVariant/{variant}"},
        "originalTotalSet": {"shopMoney": {"amount": gross}},
        "discountedTotalSet": {"shopMoney": {"amount": net}},
        "__parentId": f"gid://shopify/Order/{order}",
    }


def test_parse_orders_uses_store_dates_and_children():
    rows = [
        {**_order(1, "2026-11-02", "100"), "processedAt": "2026-11-02T03:00:00Z"},
        _line(11, 1, 7, 2, "100", "90"),
    ]
    batch = sync.parse_orders(rows, "America/New_York")
    assert batch.orders[0]["order_date"] == date(2026, 11, 1)  # 3 AM UTC = previous day in NY
    assert batch.orders[0]["customer_id"] == 1
    assert batch.lines[0]["order_id"] == 1 and batch.lines[0]["net"] == Decimal("90")
    # No subtotal from Shopify: taken from the line items, never left at zero.
    no_sub = {**_order(2, "2026-11-02", "50"), "subtotalPriceSet": None}
    batch = sync.parse_orders([no_sub, _line(12, 2, 7, 1, "50", "45")], "UTC")
    assert batch.orders[0]["subtotal"] == Decimal("45")
    products, variants = sync.parse_products(
        [
            {"id": "gid://shopify/Product/7", "title": "Tent", "status": "ACTIVE"},
            {
                "id": "gid://shopify/ProductVariant/7",
                "price": "50.00",
                "inventoryItem": {"unitCost": None},
                "__parentId": "gid://shopify/Product/7",
            },
        ]
    )
    assert products[0]["title"] == "Tent" and variants[0]["unit_cost"] is None


# --- fake Shopify --------------------------------------------------------------------


class FakeShopify:
    def __init__(self):
        self.codes: dict[str, Token] = {}
        self.exports: dict[str, list[dict]] = {}
        self.started: list[str] = []
        self.status: dict[str, str] = {}
        self.order_rows: list[dict] = []
        self.product_rows: list[dict] = []
        self.refreshed = 0
        self.dead = False

    def authorization_url(self, shop, keys, state):
        return f"https://{shop}/admin/oauth/authorize?" + urlencode(
            {"client_id": keys.client_id, "state": state}
        )

    def issue(self, scopes=("read_orders", "read_products", "read_customers")) -> str:
        code = uuid.uuid4().hex
        self.codes[code] = Token(
            access_token=f"at-{code}",
            scopes=frozenset(scopes),
            expires_at=datetime.now(UTC) + timedelta(hours=1),
            refresh_token=f"rt-{code}",
        )
        return code

    async def exchange_code(self, shop, keys, code):
        return self.codes.pop(code)

    async def refresh(self, shop, keys, refresh_token):
        self.refreshed += 1
        return Token(
            "at-fresh",
            frozenset({"read_orders"}),
            datetime.now(UTC) + timedelta(hours=1),
            "rt-fresh",
        )

    async def shop_info(self, shop, token):
        return ShopInfo("Test Store", "USD", "America/New_York", 42)

    async def start_bulk(self, shop, token, query):
        if self.dead:
            from getmatics.integrations.shopify.gateway import ReconnectNeeded

            raise ReconnectNeeded("gone")
        op = f"gid://shopify/BulkOperation/{len(self.started) + 1}"
        self.started.append(query)
        self.exports[op] = self.product_rows if "products" in query[:20] else self.order_rows
        self.status[op] = "RUNNING"
        return op

    async def bulk_status(self, shop, token, operation_id):
        st = self.status[operation_id]
        return BulkStatus(operation_id, st, None, f"https://files.test/{operation_id}", 1)

    async def download(self, url):
        return self.exports[url.removeprefix("https://files.test/")]

    def finish_all(self):
        for k in self.status:
            self.status[k] = "COMPLETED"


@pytest.fixture
def shopify():
    return FakeShopify()


@pytest.fixture
async def client(shopify):
    idp = FakeIdP()
    app = create_app(identity_provider=idp, shopify=shopify)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as c:
        c.idp = idp
        yield c


async def _new_workspace(client) -> str:
    await sign_in(client, client.idp, f"user_{uuid.uuid4().hex}", "owner@example.com")
    org = (await client.post("/api/organizations", json={"name": "Shop"})).json()
    return org["workspaces"][0]["id"]


async def _connect(client, shopify, ws_id, shop=SHOP, scopes=None, setup=False):
    params = {"workspace_id": ws_id, "shop": shop}
    if setup:
        params["setup"] = "true"
    r = await client.get("/integrations/shopify/connect", params=params)
    assert r.status_code == 302, r.text
    loc = r.headers["location"]
    if "shopify_error" in loc:
        return r
    nonce = parse_qs(urlparse(loc).query)["state"][0]
    code = shopify.issue(scopes) if scopes else shopify.issue()
    params = _sign({"code": code, "shop": shop, "state": nonce, "timestamp": "1700000000"})
    return await client.get("/integrations/shopify/callback", params=params)


async def _store_id(ws_id: str) -> uuid.UUID:
    async with system_session() as s:
        return await s.scalar(
            select(m.ShopifyStore.id).where(m.ShopifyStore.workspace_id == uuid.UUID(ws_id))
        )


# --- end to end (needs the database) --------------------------------------------------


@pytest.mark.usefixtures("database")
async def test_connect_rejects_bad_address_bad_hmac_and_missing_scope(client, shopify):
    ws_id = await _new_workspace(client)
    r = await client.get(
        "/integrations/shopify/connect", params={"workspace_id": ws_id, "shop": "evil.com"}
    )
    assert "shopify_error=address" in r.headers["location"]

    r = await client.get(
        "/integrations/shopify/connect", params={"workspace_id": ws_id, "shop": SHOP}
    )
    nonce = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    params = _sign({"code": shopify.issue(), "shop": SHOP, "state": nonce}, "wrong-secret")
    r = await client.get("/integrations/shopify/callback", params=params)
    assert "shopify_error=failed" in r.headers["location"]

    r = await _connect(client, shopify, ws_id, scopes=("read_products",))
    assert "shopify_error=scope" in r.headers["location"]

    # From onboarding: errors go back to the store step, success on to Google Ads.
    r = await _connect(client, shopify, ws_id, shop="evil.com", setup=True)
    assert (
        "setup=store" in r.headers["location"] and "shopify_error=address" in r.headers["location"]
    )
    r = await _connect(client, shopify, ws_id, scopes=("read_products",), setup=True)
    assert "setup=store" in r.headers["location"] and "tab=data" not in r.headers["location"]
    assert (await client.get(f"/api/workspaces/{ws_id}/shopify")).json()["stores"] == []
    r = await _connect(client, shopify, ws_id, setup=True)
    assert "setup=google" in r.headers["location"] and "shopify=connected" in r.headers["location"]


@pytest.mark.usefixtures("database")
async def test_store_app_list_wins_and_unknown_store_is_not_set_up(client, shopify, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "shopify_client_id", "")
    monkeypatch.setattr(s, "shopify_client_secret", type(s.shopify_client_secret)(""))
    monkeypatch.setattr(
        s, "shopify_store_apps", type(s.shopify_store_apps)(f"{SHOP}=own-id:{SECRET}")
    )
    ws_id = await _new_workspace(client)
    r = await client.get(
        "/integrations/shopify/connect", params={"workspace_id": ws_id, "shop": "other"}
    )
    assert "shopify_error=not_set_up" in r.headers["location"]
    r = await client.get(
        "/integrations/shopify/connect", params={"workspace_id": ws_id, "shop": SHOP}
    )
    assert "client_id=own-id" in r.headers["location"]


@pytest.mark.usefixtures("database")
async def test_install_link_sends_to_sign_in_then_portal(client):
    params = _sign({"shop": SHOP, "timestamp": "1700000000", "host": "abc"})
    r = await client.get("/integrations/shopify/install", params=params)
    assert r.status_code == 302 and r.headers["location"].startswith("/auth/login?next=")
    bad = await client.get("/integrations/shopify/install", params={**params, "hmac": "00"})
    assert bad.status_code == 400


@pytest.mark.usefixtures("database")
async def test_connect_sync_and_sales(client, shopify):
    ws_id = await _new_workspace(client)
    r = await _connect(client, shopify, ws_id)
    assert r.status_code == 302
    assert r.headers["location"].endswith("shopify=connected"), r.headers["location"]
    state = (await client.get(f"/api/workspaces/{ws_id}/shopify")).json()
    assert state["configured"] and state["can_manage"]
    (store,) = state["stores"]
    assert store["status"] == "connected" and store["sync_state"] == "importing_history"

    # The token is stored encrypted and tenant sessions cannot read it.
    store_id = await _store_id(ws_id)
    async with system_session() as s:
        cred = (
            await s.execute(
                select(IntegrationCredential)
                .join(
                    m.ShopifyStore,
                    m.ShopifyStore.integration_id == IntegrationCredential.integration_id,
                )
                .where(m.ShopifyStore.id == store_id)
            )
        ).scalar_one()
        assert b"at-" not in cred.refresh_token_encrypted

    # Customer 1: first order on Nov 1 (outside the period), again on Nov 20.
    # Customer 2: first order Nov 21, refunded 10 on Nov 22. Test and cancelled orders ignored.
    shopify.order_rows = [
        _order(1, "2026-11-01", "50", customer=1),
        _line(11, 1, 7, 1, "50", "50"),
        _order(2, "2026-11-20", "90", "10", customer=1),
        _line(21, 2, 7, 2, "100", "90"),
        _order(
            3,
            "2026-11-21",
            "40",
            customer=2,
            refunds=[("2026-11-22", "10")],
            utm={"source": "google", "medium": "cpc", "campaign": "x"},
        ),
        _line(31, 3, 8, 1, "40", "40"),
        _order(4, "2026-11-21", "999", customer=3, test=True),
        _order(5, "2026-11-21", "999", customer=4, cancelled="2026-11-21T12:00:00Z"),
    ]
    shopify.product_rows = [
        {"id": "gid://shopify/Product/7", "title": "Tent", "status": "ACTIVE"},
        {
            "id": "gid://shopify/ProductVariant/7",
            "price": "50",
            "sku": "T",
            "inventoryItem": {"unitCost": {"amount": "20"}},
            "__parentId": "gid://shopify/Product/7",
        },
        {"id": "gid://shopify/Product/8", "title": "Stove", "status": "ACTIVE"},
        {
            "id": "gid://shopify/ProductVariant/8",
            "price": "40",
            "sku": "S",
            "inventoryItem": {"unitCost": {"amount": "15"}},
            "__parentId": "gid://shopify/Product/8",
        },
    ]

    now = datetime(2026, 11, 25, 12, tzinfo=UTC)
    assert await sync.sync_store(shopify, store_id, now) == "started:history"
    assert "created_at:>='2026-05-25'" in shopify.started[0]
    assert await sync.sync_store(shopify, store_id, now) == "waiting"
    shopify.finish_all()
    assert await sync.sync_store(shopify, store_id, now) == "imported:history:5"
    assert await sync.sync_store(shopify, store_id, now) == "started:products"
    shopify.finish_all()
    assert await sync.sync_store(shopify, store_id, now) == "imported:products:2"
    # The history export counts as the first order refresh: next one 30 minutes later,
    # for orders changed since the history export started (minus 10 minutes overlap).
    assert await sync.sync_store(shopify, store_id, now) == "idle"
    later = now + timedelta(minutes=31)
    assert await sync.sync_store(shopify, store_id, later) == "started:orders"
    assert "updated_at:>='2026-11-25T11:50:00+00:00'" in shopify.started[-1]
    shopify.finish_all()
    assert (await sync.sync_store(shopify, store_id, later)).startswith("imported:orders")
    assert await sync.sync_store(shopify, store_id, later) == "idle"

    store = (await client.get(f"/api/workspaces/{ws_id}/shopify")).json()["stores"][0]
    assert store["name"] == "Test Store" and store["currency_code"] == "USD"
    assert store["orders"] == 5 and store["variants_with_cost"] == 2
    assert store["excluded_orders"] == 2
    assert store["customers_count"] == 42

    # Ad spend of 50 USD in the period, via a Google Ads account in the same workspace.
    async with system_session() as s:
        org = await s.scalar(
            text("SELECT organization_id FROM workspaces WHERE id = :w"), {"w": ws_id}
        )
        integ = uuid.uuid4()
        acct = uuid.uuid4()
        await s.execute(
            text(
                "INSERT INTO integrations (id, organization_id, provider, status, created_at,"
                " updated_at) VALUES (:i, :o, 'google_ads', 'connected', now(), now())"
            ),
            {"i": integ, "o": org},
        )
        await s.execute(
            text(
                "INSERT INTO ad_accounts (id, organization_id, workspace_id, integration_id,"
                " customer_id, login_customer_id, currency_code, selected, created_at,"
                " updated_at, is_manager, is_test_account, level, accessible, history_months,"
                " history_paused) VALUES (:a, :o, :w, :i, 123, 123, 'USD', true, now(), now(),"
                " false, false, 0, true, 6, false)"
            ),
            {"a": acct, "o": org, "w": ws_id, "i": integ},
        )
        await s.execute(
            text(
                "INSERT INTO gads_campaign_daily (workspace_id, ad_account_id, date, campaign_id,"
                " cost_micros) VALUES (:w, :a, '2026-11-20', 1, 50000000)"
            ),
            {"w": ws_id, "a": acct},
        )

    async with tenant_session(await _user_id(client)) as s:
        out = await sales.summary(s, uuid.UUID(ws_id), date(2026, 11, 15), date(2026, 11, 24))
    (cur,) = out["currencies"]
    t = cur["totals"]
    assert t["orders"] == 2
    assert t["gross_sales"] == Decimal("140.00")  # (90 + 10) + 40
    assert t["discounts"] == Decimal("10.00") and t["refunds"] == Decimal("10.00")
    assert t["net_sales"] == Decimal("120.00")
    assert t["average_order_value"] == Decimal("65.00")
    assert t["new_customers"] == 1 and t["returning_customers"] == 1
    assert t["product_cost"] == Decimal("55.00") and t["cost_coverage"] == Decimal("1.0000")
    b = cur["blended"]
    assert b["ad_spend"] == Decimal("50.00") and b["total_roas"] == Decimal("2.40")
    assert b["cost_per_new_customer"] == Decimal("50.00")
    assert b["estimated_profit"] == Decimal("15.00")  # 120 - 55 - 50
    assert cur["profit"]["profit_from_orders"] == Decimal("15.00")
    assert "shipping, payment fees and fixed monthly costs not included" in cur["profit"]["basis"]
    assert cur["top_products"][0]["product"] == "Tent"
    assert cur["top_products"][0]["gross_profit"] == Decimal("50.00")
    assert {c["source"] for c in cur["channels"]} == {"google / cpc", "web"}
    assert len(cur["daily"]) == 10
    assert cur["previous"]["orders"] == 0

    # Costs the owner enters lower the same estimated profit everywhere.
    costs_url = f"/api/workspaces/{ws_id}/costs"
    r = await client.put(
        costs_url,
        json={
            "currency": "USD",
            "items": [
                {"kind": "payment_fee", "percent": 10, "amount": 1},
                {"kind": "fixed_monthly", "amount": 30},
                {"kind": "shipping", "amount": 3, "start_date": "2026-12-01"},
            ],
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["store_currencies"] == ["USD"] and len(r.json()["items"]) == 3
    q = {"start": "2026-11-15", "end": "2026-11-24", "compare": "year"}
    api = (await client.get(f"/api/workspaces/{ws_id}/sales", params=q)).json()
    assert api["previous_period"] == {"start": "2025-11-15", "end": "2025-11-24"}
    prof = api["currencies"][0]["profit"]
    lines = {x["key"]: float(x["amount"]) for x in prof["lines"]}
    fees = round((130 + float(t["shipping"])) * 0.1 + 2, 2)
    assert lines == {
        "net_sales": 120,
        "product_cost": -55,
        "ad_spend": -50,
        "payment_fees": -fees,
        "fixed_costs": -10,
    }
    assert float(prof["profit_from_orders"]) == pytest.approx(15 - fees)
    assert float(prof["estimated_profit"]) == pytest.approx(5 - fees)
    assert prof["not_comparable"]  # last year is before the imported history
    # Before the imported history there are no orders, so no profit either.
    q = {"start": "2026-05-01", "end": "2026-11-24"}
    api = (await client.get(f"/api/workspaces/{ws_id}/sales", params=q)).json()
    assert api["currencies"][0]["profit"]["status"] == "before_store_history"
    assert api["currencies"][0]["blended"]["estimated_profit"] is None
    # Ad platforms left out (questions sent to the AI service): no profit figure at all.
    async with tenant_session(await _user_id(client)) as s:
        out = await sales.summary(
            s, uuid.UUID(ws_id), date(2026, 11, 15), date(2026, 11, 24), ad_platforms=["meta_ads"]
        )
    assert out["currencies"][0]["profit"]["status"] == "ad_spend_left_out"
    assert out["currencies"][0]["blended"]["estimated_profit"] is None

    # Without costs in Shopify: the products are listed, and an average margin fills in.
    async with system_session() as s:
        before = (
            await s.execute(text("SELECT store_id, variant_id, unit_cost FROM shop_variants"))
        ).all()
        await s.execute(text("UPDATE shop_variants SET unit_cost = NULL"))
    q = {"start": "2026-11-15", "end": "2026-11-24"}
    cur = (await client.get(f"/api/workspaces/{ws_id}/sales", params=q)).json()["currencies"][0]
    assert cur["profit"]["status"] == "needs_product_costs"
    assert cur["profit"]["products_without_cost"][0]["product"] == "Tent"
    await client.put(
        costs_url,
        json={"currency": "USD", "items": [{"kind": "average_margin", "percent": 40}]},
    )
    cur = (await client.get(f"/api/workspaces/{ws_id}/sales", params=q)).json()["currencies"][0]
    assert cur["profit"]["status"] == "ok" and cur["profit"]["rough"] is True
    async with system_session() as s:
        for row in before:
            await s.execute(
                text(
                    "UPDATE shop_variants SET unit_cost = :c "
                    "WHERE store_id = :s AND variant_id = :v"
                ),
                {"c": row.unit_cost, "s": row.store_id, "v": row.variant_id},
            )
    await client.put(costs_url, json={"currency": "USD", "items": []})

    # Store setting: count test orders too (order 4 is a test order on Nov 21).
    store_url = f"/api/workspaces/{ws_id}/shopify/stores/{store['id']}"
    r = await client.put(store_url, json={"include_test_orders": True})
    assert r.status_code == 200, r.text
    on = r.json()["stores"][0]
    assert on["include_test_orders"] is True and on["history_months"] == store["history_months"]
    assert on["excluded_orders"] == 1 and on["test_orders"] == 1
    async with tenant_session(await _user_id(client)) as s:
        out = await sales.summary(s, uuid.UUID(ws_id), date(2026, 11, 15), date(2026, 11, 24))
    assert out["currencies"][0]["totals"]["orders"] == 3
    r = await client.put(store_url, json={"include_test_orders": False})
    assert r.json()["stores"][0]["excluded_orders"] == 2

    # Insights: store questions are answered from Shopify, with Google Ads spend.
    from getmatics.metrics import insights, service

    async with tenant_session(await _user_id(client)) as s:
        scope = await service.resolve(s, uuid.UUID(ws_id), date(2026, 11, 15), date(2026, 11, 24))
        out = await insights.insights(s, scope, today=date(2026, 11, 25))
    qs = {q["id"]: q for q in out["questions"]}
    assert qs["net_revenue"]["status"] == "answered"
    assert "$120.00 net sales" in qs["net_revenue"]["answer"]
    assert qs["cac"]["status"] == "answered" and "$50.00" in qs["cac"]["answer"]
    assert qs["profit"]["status"] == "answered" and "$15.00" in qs["profit"]["answer"]
    assert qs["best_sellers"]["answer"].startswith("“Tent”")
    assert qs["sales_last_month"]["status"] == "answered"
    assert qs["top_countries"]["status"] == "partial"  # store countries not included
    assert "Store:" in qs["compare_periods"]["answer"]
    assert qs["compare_periods"]["status"] == "answered"
    assert {x["id"]: x["connected"] for x in out["sources"]}["product_costs"]


async def _user_id(client) -> uuid.UUID:
    return uuid.UUID((await client.get("/api/me")).json()["id"])


@pytest.mark.usefixtures("database")
async def test_refresh_reconnect_and_disconnect(client, shopify):
    ws_id = await _new_workspace(client)
    await _connect(client, shopify, ws_id)
    store_id = await _store_id(ws_id)
    # An almost expired token is refreshed and the new one saved.
    async with system_session() as s:
        store = await s.get(m.ShopifyStore, store_id)
        cred = await s.get(IntegrationCredential, store.integration_id)
        from getmatics.integrations import crypto

        tok = Token.from_json(crypto.decrypt(cred.refresh_token_encrypted))
        tok.expires_at = datetime.now(UTC) + timedelta(minutes=1)
        cred.refresh_token_encrypted = crypto.encrypt(tok.to_json())
    assert await sync.sync_store(shopify, store_id) == "started:history"
    assert shopify.refreshed == 1

    # Shopify refuses: the store needs reconnecting and stops syncing.
    async with system_session() as s:
        await s.execute(
            text("UPDATE shopify_stores SET bulk_operation_id = NULL WHERE id = :i"),
            {"i": store_id},
        )
    shopify.dead = True
    assert await sync.sync_store(shopify, store_id) == "reconnect"
    store = (await client.get(f"/api/workspaces/{ws_id}/shopify")).json()["stores"][0]
    assert store["status"] == "needs_reconnect"
    assert store_id not in await sync.active_store_ids()

    # Reconnecting the same store reuses it; then disconnect keeps the data.
    shopify.dead = False
    await _connect(client, shopify, ws_id)
    assert await _store_id(ws_id) == store_id
    r = await client.delete(f"/api/workspaces/{ws_id}/shopify/stores/{store_id}")
    assert r.json()["stores"][0]["status"] == "disconnected"
    r = await client.delete(
        f"/api/workspaces/{ws_id}/shopify/stores/{store_id}", params={"delete_data": "true"}
    )
    assert r.json()["stores"] == []


@pytest.mark.usefixtures("database")
async def test_history_change_and_sync_now(client, shopify):
    ws_id = await _new_workspace(client)
    await _connect(client, shopify, ws_id)
    store_id = await _store_id(ws_id)
    async with system_session() as s:
        await s.execute(
            text(
                "UPDATE shopify_stores SET history_done = true, history_from = '2026-05-01',"
                " orders_synced_at = now(), products_synced_at = now() WHERE id = :i"
            ),
            {"i": store_id},
        )
    assert await sync.sync_store(shopify, store_id) == "idle"
    r = await client.post(f"/api/workspaces/{ws_id}/shopify/stores/{store_id}/sync")
    assert r.status_code == 200
    assert await sync.sync_store(shopify, store_id) == "started:products"
    r = await client.put(
        f"/api/workspaces/{ws_id}/shopify/stores/{store_id}", json={"history_months": 24}
    )
    st = r.json()["stores"][0]
    assert st["history_months"] == 24 and not st["history_done"]


@pytest.mark.usefixtures("database")
async def test_webhooks_need_valid_signature(client, shopify):
    ws_id = await _new_workspace(client)
    await _connect(client, shopify, ws_id)
    body = json.dumps({"shop_domain": SHOP}).encode()

    def headers(topic, secret=SECRET):
        sig = base64.b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest()).decode()
        return {
            "X-Shopify-Hmac-Sha256": sig,
            "X-Shopify-Topic": topic,
            "X-Shopify-Shop-Domain": SHOP,
            "Content-Type": "application/json",
        }

    r = await client.post(
        "/integrations/shopify/webhooks", content=body, headers=headers("shop/redact", "x")
    )
    assert r.status_code == 401
    r = await client.post(
        "/integrations/shopify/webhooks", content=body, headers=headers("app/uninstalled")
    )
    assert r.status_code == 200
    st = (await client.get(f"/api/workspaces/{ws_id}/shopify")).json()["stores"][0]
    assert st["status"] == "needs_reconnect"
    r = await client.post(
        "/integrations/shopify/webhooks", content=body, headers=headers("shop/redact")
    )
    assert (await client.get(f"/api/workspaces/{ws_id}/shopify")).json()["stores"] == []

    # Shopify's review checks: an unknown shop with a valid signature gets 200, a
    # missing signature 401, for every compliance topic.
    other = {**headers("customers/data_request"), "X-Shopify-Shop-Domain": "unknown.myshopify.com"}
    for topic in ("customers/data_request", "customers/redact", "shop/redact"):
        other["X-Shopify-Topic"] = topic
        r = await client.post("/integrations/shopify/webhooks", content=body, headers=other)
        assert r.status_code == 200, topic
    no_sig = {k: v for k, v in other.items() if k != "X-Shopify-Hmac-Sha256"}
    r = await client.post("/integrations/shopify/webhooks", content=body, headers=no_sig)
    assert r.status_code == 401


@pytest.mark.usefixtures("database")
async def test_other_users_cannot_see_store_or_sales(client, shopify):
    ws_id = await _new_workspace(client)
    await _connect(client, shopify, ws_id)
    store_id = await _store_id(ws_id)
    async with system_session() as s:
        await s.execute(
            text(
                "INSERT INTO shop_orders (workspace_id, store_id, order_id, created_at,"
                " processed_at, updated_at, order_date, subtotal) VALUES (:w, :s, 1, now(),"
                " now(), now(), current_date, 10)"
            ),
            {"w": ws_id, "s": store_id},
        )
    await sign_in(client, client.idp, f"user_{uuid.uuid4().hex}", "stranger@example.com")
    assert (await client.get(f"/api/workspaces/{ws_id}/shopify")).status_code == 404
    other = await _user_id(client)
    async with tenant_session(other) as s:
        assert (await s.execute(text("SELECT count(*) FROM shop_orders"))).scalar() == 0
        assert (await s.execute(text("SELECT count(*) FROM shopify_stores"))).scalar() == 0
    async with system_session() as s:
        integ = await s.scalar(
            select(Integration).join(m.ShopifyStore).where(m.ShopifyStore.id == store_id)
        )
        assert integ.status == IntegrationStatus.CONNECTED
