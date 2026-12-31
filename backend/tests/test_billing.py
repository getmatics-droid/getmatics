"""Paid plans: who is on which plan, what each plan allows, and Stripe."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from urllib.parse import parse_qsl

import httpx
import pytest
from sqlalchemy import func, select, update
from test_ai_connections import authorize, connect, mcp_client, register, rpc
from test_api import sign_in
from test_cross_tenant import _add_member, _me, _org_of, user_client
from test_metrics import seed_metrics

from getmatics import ask
from getmatics.billing import credits, plans, service
from getmatics.billing import stripe as stripe_module
from getmatics.billing.__main__ import setup
from getmatics.billing.models import subscriptions
from getmatics.billing.stripe import StripeGateway, form, verify_signature
from getmatics.config import get_settings
from getmatics.db import system_session
from getmatics.integrations.models import AdAccount
from getmatics.metrics import insights
from getmatics.sync import planner
from getmatics.sync import tables as t
from getmatics.tenancy.models import Organization, User, Workspace, WorkspaceRole

TODAY = date(2027, 3, 1)
SINCE = datetime(2026, 5, 1, tzinfo=UTC)
SECRET = "whsec_test"


# --- which plan -----------------------------------------------------------------------


@pytest.fixture
def cfg(monkeypatch):
    s = get_settings()

    def change(**values):
        for k, v in values.items():
            if k.startswith("stripe_") and k != "stripe_api_base_url":
                v = type(s.stripe_secret_key)(v)
            monkeypatch.setattr(s, k, v)

    change(
        billing_access="m@example.com, ai@example.com",
        billing_starts_on=date(2026, 1, 1),
        stripe_secret_key="sk_test_x",
        stripe_webhook_secret=SECRET,
    )
    return change


def _row(n=0, account=None, email="m@example.com", **kw):
    return plans.Row(uuid.uuid4(), account or uuid.uuid4(), email, SINCE + timedelta(days=n), **kw)


def _names(rows, today=TODAY):
    out = plans.decide(rows, today)
    return [out[r.id].name for r in rows]


def test_nobody_has_a_plan_until_billing_is_switched_on(cfg):
    for off in ({"billing_access": ""}, {"billing_starts_on": None}):
        cfg(**{"billing_access": "all", "billing_starts_on": date(2026, 1, 1), **off})
        assert not get_settings().billing_active
        assert _names([_row()]) == ["off"]
    cfg(billing_access="m@example.com", billing_starts_on=date(2027, 4, 1))
    assert _names([_row()]) == ["off"]  # not yet
    cfg(billing_starts_on=date(2026, 1, 1))
    assert _names([_row(email="someone@example.com"), _row(email="M@example.com")]) == [
        "off",
        "free",
    ]


def test_everyone_only_with_real_payments(cfg):
    cfg(billing_access="all")
    assert _names([_row()]) == ["off"]  # a test key must never limit customers
    cfg(stripe_secret_key="sk_live_x")
    assert _names([_row()]) == ["free"]
    cfg(stripe_webhook_secret="")
    assert _names([_row()]) == ["off"]


def test_one_free_workspace_per_account(cfg):
    me = uuid.uuid4()
    assert _names([_row(i, me) for i in range(3)]) == ["free", "locked", "locked"]


def test_paid_and_archived_workspaces_leave_the_free_one_unused(cfg):
    me = uuid.uuid4()
    rows = [_row(0, me, paid=True), _row(1, me, archived=True), _row(2, me), _row(3, me)]
    assert _names(rows) == ["pro", "free", "free", "locked"]


def test_exempt_accounts_are_not_limited(cfg):
    cfg(billing_exempt="reviewer@example.com", billing_access="all", stripe_secret_key="sk_live_x")
    assert _names([_row(email="Reviewer@example.com"), _row()]) == ["included", "free"]


def test_history_limit(cfg):
    today = datetime.now(UTC).date()
    free, pro = plans.Plan("free"), plans.Plan("pro")
    assert not plans.too_old(free, None) and not plans.too_old(free, today - timedelta(days=30))
    assert plans.too_old(free, today - timedelta(days=32))
    assert plans.too_old(free, None, today - timedelta(days=5))  # its default start is older
    assert not plans.too_old(pro, date(2020, 1, 1))


def test_basic_insights_keep_the_most_urgent():
    def rec(sev):
        return {"severity": sev, "id": uuid.uuid4().hex}

    ranked = sorted({"critical", "high", "medium", "low", "good"}, key=insights._rank)
    out = insights.basic(
        {
            "alerts": [rec(ranked[2]), rec("none")],
            "recommendations": [rec(ranked[0]), rec(ranked[1]), rec(ranked[3])],
            "headline": {"cost": 1},
            "questions": [{"status": "ok"}, {"status": "unavailable"}],
        }
    )
    assert out["limited"] == {"shown": 3, "hidden": 1, "questions": 1} and not out["questions"]
    assert out["headline"] == {"cost": 1}
    assert len(out["alerts"]) == 1 and len(out["recommendations"]) == 2


# --- what each plan allows ------------------------------------------------------------


async def _set_sub(ws, status="active", livemode=False, **kw) -> str:
    sub = f"sub_{uuid.uuid4().hex}"
    async with system_session() as s:
        await s.execute(
            subscriptions.insert().values(
                stripe_subscription_id=sub, workspace_id=ws, livemode=livemode, status=status, **kw
            )
        )
    return sub


def _recent():
    today = datetime.now(UTC).date()
    return {"start": str(today - timedelta(days=30)), "end": str(today - timedelta(days=1))}


OLD = {"start": "2026-09-01", "end": "2026-09-30"}


@pytest.mark.usefixtures("database")
async def test_free_limits_and_pro(cfg):
    async with user_client() as c:
        ws = await seed_metrics(c)
        base = f"/api/workspaces/{ws}"
        cfg(billing_starts_on=date(2099, 1, 1))
        assert (await c.get(base)).json()["plan"]["name"] == "off"
        assert (await c.get(f"{base}/metrics/summary", params=OLD)).status_code == 200
        _, tokens = await connect(c, ws)  # ChatGPT connected before plans applied
        cfg(billing_starts_on=date(2026, 1, 1))

        assert (await c.get("/api/me")).json()["organizations"][0]["workspaces"][0]["plan"] == {
            "name": "free",
            "full": False,
        }
        for path in ("metrics/summary", "metrics/trend", "metrics/insights", "sales", "website"):
            r = await c.get(f"{base}/{path}", params=OLD)
            assert r.status_code == 402 and "last 30 days" in r.json()["detail"], path
            r = await c.get(f"{base}/{path}", params=_recent())
            assert r.status_code == 200, r.text
        r = await c.get(f"{base}/metrics/insights", params=_recent())
        assert r.json()["limited"]["shown"] <= 3
        for path in ("reports/campaign_daily/export", "fixes", "client-report?month=2026-11"):
            r = await c.get(f"{base}/{path}")
            assert r.status_code == 402 and "Pro" in r.json()["detail"], path
        # Sources can still be connected and are listed.
        assert (await c.get(f"{base}/google-ads")).status_code == 200
        assert (await c.get(f"{base}/sync")).status_code == 200
        r = await c.post(f"{base}/sync/history", json={"account": "1110000011", "paused": False})
        assert r.status_code == 402

        # ChatGPT and Claude are locked: the old connection and new ones.
        async with mcp_client() as m:
            assert (await rpc(m, tokens["access_token"], "tools/list")).status_code == 401
        with pytest.raises(AttributeError):  # a page without a consent form
            await authorize(c, await register(c), ws)

        sub = await _set_sub(ws)
        assert (await c.get(base)).json()["plan"]["name"] == "pro"
        assert (await c.get(f"{base}/metrics/summary", params=OLD)).status_code == 200
        assert (await c.get(f"{base}/reports/campaign_daily/export")).status_code == 200
        assert (await c.get(f"{base}/fixes")).status_code == 200
        async with mcp_client() as m:  # works again without connecting again
            assert (await rpc(m, tokens["access_token"], "tools/list")).status_code == 200

        # A failed payment keeps Pro while Stripe retries; a cancelled plan ends it.
        async def status(value):
            async with system_session() as s:
                await s.execute(
                    update(subscriptions)
                    .where(subscriptions.c.stripe_subscription_id == sub)
                    .values(status=value)
                )
            return (await c.get(base)).json()["plan"]["name"]

        assert await status("past_due") == "pro"
        assert await status("unpaid") == "free"
        assert await status("canceled") == "free"
        await _set_sub(ws, livemode=True)
        assert (await c.get(base)).json()["plan"]["name"] == "free"  # not this mode's payment


@pytest.mark.usefixtures("database")
async def test_second_workspace_is_locked_until_paid(cfg):
    async with user_client() as c, user_client() as other:
        ws = await seed_metrics(c)
        r = await c.post(f"/api/organizations/{await _org_of(ws)}/workspaces", json={"name": "2"})
        second = uuid.UUID(r.json()["id"])
        assert r.json()["plan"]["name"] == "locked"
        base = f"/api/workspaces/{second}"
        for path in ("metrics/summary", "sales", "ask", "targets", "fixes"):
            r = await c.get(f"{base}/{path}")
            assert r.status_code == 402 and "needs the Pro plan" in r.json()["detail"], path
        rows = (await c.get(f"/api/organizations/{await _org_of(ws)}/overview")).json()["clients"]
        assert sorted(x["plan"]["name"] for x in rows) == ["free", "locked"]
        # Someone else learns nothing, not even that it exists.
        await seed_metrics(other)
        assert (await other.get(f"{base}/metrics/summary")).status_code == 404
        assert (await other.get(f"{base}/billing")).status_code == 404

        # Another organization by the same person is no way around it.
        r = await c.post("/api/organizations", json={"name": "Again"})
        assert r.json()["workspaces"][0]["plan"]["name"] == "locked"

        # Locked workspaces stop syncing, others go on.
        async with system_session() as s:
            accounts = (
                await s.scalars(select(AdAccount).where(AdAccount.workspace_id == ws))
            ).all()
            assert await plans.unlocked(s, list(accounts)) == list(accounts)
            await s.execute(
                update(AdAccount).where(AdAccount.workspace_id == ws).values(workspace_id=second)
            )
        async with system_session() as s:
            assert await planner.active_accounts(s, second) == []


@pytest.mark.usefixtures("database")
async def test_free_imports_no_older_history(cfg):
    async with user_client() as c:
        ws = await seed_metrics(c)
        j = t.sync_jobs.c
        count = select(func.count()).where(
            j.workspace_id == ws, j.kind.in_(["backfill", "monthly"]), j.status == "queued"
        )
        assert await planner.plan("manual", workspace_id=ws) > 0
        async with system_session() as s:
            assert await s.scalar(count) == 0
        await _set_sub(ws)
        await planner.plan("manual", workspace_id=ws)
        async with system_session() as s:
            assert await s.scalar(count) > 0


@pytest.mark.usefixtures("database")
async def test_five_credits_a_week(cfg, monkeypatch):
    async with user_client() as c:
        ws = await seed_metrics(c)
        url = f"/api/workspaces/{ws}/ask"
        q = {"question": "What should I fix first?"}
        assert (await c.post(url, json={**q, **OLD})).status_code == 402
        got = (await c.get(url)).json()["credits"]
        assert got["weekly_left"] == got["weekly"] == 5  # a refused question costs nothing
        r = await c.post(url, json={"question": "zzzz qqqq xxxx"})
        assert r.json()["source"] == "none"  # nor does one without an answer
        assert r.json()["credits"]["weekly_left"] == 5

        async def answered(*args, **kwargs):  # the seeded figures are older than 30 days
            return {"source": "built_in", "answer": "This one."}

        monkeypatch.setattr(ask, "answer", answered)
        for left in (4, 3, 2, 1, 0):  # the question box and the chat page share them
            r = await c.post(url, json={**q, "page": "chat" if left % 2 else "overview"})
            assert r.status_code == 200 and r.json()["credits"]["weekly_left"] == left
        ask._usage.clear()  # a restart gives none back
        r = await c.post(url, json=q)
        assert r.status_code == 402 and "credits for this week" in r.json()["detail"]
        # Nor does another workspace.
        await c.post(f"/api/workspaces/{ws}/archive")
        r = await c.post("/api/organizations", json={"name": "Again"})
        other = r.json()["workspaces"][0]
        assert other["plan"]["name"] == "free"
        r = await c.get(f"/api/workspaces/{other['id']}/ask")
        assert r.json()["credits"]["weekly_left"] == 0
        monkeypatch.setattr(credits, "_week", lambda: date(2030, 1, 7))
        r = await c.get(f"/api/workspaces/{other['id']}/ask")
        assert r.json()["credits"]["weekly_left"] == 5


@pytest.mark.usefixtures("database")
async def test_referral_earns_credits_when_the_friend_pays(fake, monkeypatch):
    async with user_client() as c, user_client() as friend:
        _use(friend, fake)
        ws = await seed_metrics(c)
        bill = f"/api/workspaces/{ws}/billing"
        ref = (await c.get(bill)).json()["referral"]
        assert ref["credits_each"] == 25 and ref["joined"] == 0
        path = ref["link"].removeprefix("http://testserver")
        # Someone who already has an account is not a referral.
        await c.get(path)
        await sign_in(c, c.idp, f"user_{uuid.uuid4().hex}", "x@example.com")  # new: counts
        await c.get(path)
        r = await friend.get(path)
        assert r.status_code == 302 and r.headers["location"] == "/signup/"
        theirs = await seed_metrics(friend)  # signs up
        workos = f"user_{uuid.uuid4().hex}"
        assert "gm_ref" not in friend.cookies

        async def seen():
            async with system_session() as s:
                user = await s.scalar(
                    select(User.id).where(User.email == "m@example.com").where(User.id == me)
                )
            return await credits.referral(user)

        async with system_session() as s:
            me = await s.scalar(
                select(Organization.created_by)
                .join(Workspace, Workspace.organization_id == Organization.id)
                .where(Workspace.id == ws)
            )
        assert (await seen())["joined"] == 2 and workos
        assert (await credits.balance(ws))["earned"] == 0
        sub = fake.subscription(theirs)
        for _ in range(2):  # once per person, whatever happens to the plan later
            await _event(friend, "customer.subscription.created", sub)
            sub["cancel_at_period_end"] = True
        second = fake.subscription(theirs)
        await _event(friend, "customer.subscription.created", second)
        assert (await credits.balance(ws))["earned"] == 25
        assert (await seen())["paid"] == 1

        # Weekly credits first, then earned ones.
        monkeypatch.setattr(get_settings(), "free_credits_per_week", 1)
        assert await credits.take(ws) and (await credits.balance(ws))["earned"] == 25
        assert await credits.take(ws) and (await credits.balance(ws))["earned"] == 24
        await credits.give_back(ws, "earned")
        assert (await credits.balance(ws))["earned"] == 25
        # On Pro they are used once the day's questions run out.
        assert await credits.take_earned(ws)


# --- Stripe ---------------------------------------------------------------------------


def test_form_encoding():
    assert form({"a": [{"b": 1}], "c": True, "d": None, "e": {"f": "x"}}) == {
        "a[0][b]": "1",
        "c": "true",
        "e[f]": "x",
    }


def _sign(body: bytes, stamp: int | None = None, secret=SECRET) -> str:
    stamp = stamp or int(time.time())
    mac = hmac.new(secret.encode(), f"{stamp}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={stamp},v1={'0' * 64},v1={mac},v0=x"


def test_webhook_signature():
    assert verify_signature(b"{}", _sign(b"{}"), SECRET)
    assert not verify_signature(b"{} ", _sign(b"{}"), SECRET)
    assert not verify_signature(b"{}", _sign(b"{}", secret="other"), SECRET)
    assert not verify_signature(b"{}", _sign(b"{}", int(time.time()) - 301), SECRET)
    assert not verify_signature(b"{}", _sign(b"{}", secret=""), "")
    assert not verify_signature(b"{}", "", SECRET) and not verify_signature(b"{}", "t=é", SECRET)


class FakeStripe:
    """Enough of Stripe's API, in memory."""

    def __init__(self):
        self.objects: dict[str, dict] = {}
        self.calls: list[tuple[str, str, dict]] = []

    def add(self, kind: str, id_: str, **values) -> dict:
        self.objects[f"{kind}/{id_}"] = {"id": id_, **values}
        return self.objects[f"{kind}/{id_}"]

    def subscription(self, ws, status="active", interval="month", customer="cus_1", **kw) -> dict:
        end = int(time.time()) + 30 * 86400
        price = {"recurring": {"interval": interval}}
        item = {"id": "si_1", "current_period_end": end, "price": price}
        return self.add(
            "subscriptions",
            f"sub_{uuid.uuid4().hex}",
            status=status,
            customer=customer,
            livemode=False,
            cancel_at=None,
            cancel_at_period_end=False,
            metadata={"app": "getmatics", "workspace_id": str(ws)},
            items={"data": [item]},
            **kw,
        )

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/v1/")
        data = dict(parse_qsl(request.content.decode())) or dict(request.url.params)
        self.calls.append((request.method, path, data))
        if path in self.objects:
            if request.method == "POST":
                self.objects[path].update(data)
            return httpx.Response(200, json=self.objects[path])
        if request.method == "GET":
            if path.count("/") and path.split("/")[0] == "subscriptions":
                return httpx.Response(404, json={"error": {"code": "resource_missing"}})
            rows = [v for k, v in self.objects.items() if k.rsplit("/", 1)[0] == path]
            for key in ("customer", "status"):
                if key in data:
                    rows = [r for r in rows if r.get(key) == data[key]]
            return httpx.Response(200, json={"data": rows, "has_more": False})
        if path.endswith("/expire"):
            self.objects[path.removesuffix("/expire")]["status"] = "expired"
            return httpx.Response(200, json={})
        id_ = data.get("id") or f"new_{uuid.uuid4().hex}"
        made = self.add(
            path,
            id_,
            url=f"https://stripe.test/{id_}",
            secret="whsec_new",
            **{k: v for k, v in data.items() if k not in ("id", "url")},
        )
        if path == "checkout/sessions":
            made["metadata"] = {"workspace_id": data["metadata[workspace_id]"]}
            made["status"] = "open"
        return httpx.Response(200, json=made)

    def sent(self, method: str, path: str) -> list[dict]:
        return [d for m, p, d in self.calls if m == method and p == path]


@pytest.fixture
def fake(cfg):
    f = FakeStripe()
    for interval, key in stripe_module.LOOKUP_KEYS.items():
        f.add("prices", f"price_{interval}", lookup_key=key)
    f.add("billing_portal/configurations", "bpc_1", metadata={"app": "getmatics"})
    return f


def _use(c, fake) -> None:
    client = httpx.AsyncClient(transport=httpx.MockTransport(fake.handle))
    c._transport.app.state.stripe = StripeGateway(get_settings(), client)


async def _event(c, kind, obj, livemode=False):
    body = json.dumps(
        {"id": "evt_1", "type": kind, "livemode": livemode, "data": {"object": obj}}
    ).encode()
    return await c.post(
        "/billing/stripe/webhook", content=body, headers={"Stripe-Signature": _sign(body)}
    )


@pytest.mark.usefixtures("database")
async def test_pay_change_and_cancel(fake):
    async with user_client() as c:
        _use(c, fake)
        ws = await seed_metrics(c)
        url = f"/api/workspaces/{ws}/billing"
        b = (await c.get(url)).json()
        assert b["prices"] == {"month": 19.99, "year": 179.88} and b["subscription"] is None
        assert b["can_manage"] and b["can_pay"] and b["test_mode"]
        assert (await c.post(f"{url}/portal", json={"action": "cancel"})).status_code == 409

        r = await c.post(f"{url}/checkout", json={"interval": "year"})
        assert r.status_code == 200, r.text
        sent = fake.sent("POST", "checkout/sessions")[0]
        assert sent["mode"] == "subscription" and sent["line_items[0][price]"] == "price_year"
        assert sent["subscription_data[metadata][workspace_id]"] == str(ws)
        assert sent["success_url"].endswith("&checkout={CHECKOUT_SESSION_ID}")
        # Asking again replaces the first payment page and reuses the customer.
        assert (await c.post(f"{url}/checkout", json={"interval": "month"})).status_code == 200
        sessions = [v for k, v in fake.objects.items() if k.startswith("checkout/")]
        assert [s["status"] for s in sessions] == ["expired", "open"]
        assert len(fake.sent("POST", "customers")) == 1
        # A customer deleted in Stripe is replaced.
        fake.objects[f"customers/{sent['customer']}"]["deleted"] = True
        assert (await c.post(f"{url}/checkout", json={"interval": "year"})).status_code == 200
        assert len(fake.sent("POST", "customers")) == 2
        sent = fake.sent("POST", "checkout/sessions")[-1]
        customer = sent["customer"]
        # Stripe's Managed Payments refuses these.
        assert not [k for k in sent if k.startswith(("automatic_tax", "customer_update"))]

        # Paid. The person comes back before the webhook arrives.
        sub = fake.subscription(ws, interval="year", customer=customer)
        done = fake.add(
            "checkout/sessions", "cs_1", subscription=sub["id"], metadata={"workspace_id": str(ws)}
        )
        b = (await c.post(f"{url}/refresh", json={"checkout": done["id"]})).json()
        assert b["plan"]["name"] == "pro" and b["subscription"]["interval"] == "year"
        assert (await _event(c, "checkout.session.completed", done)).status_code == 200
        assert (await c.post(f"{url}/checkout", json={"interval": "year"})).status_code == 409

        for action, flow in (
            ("cancel", "subscription_cancel"),
            ("month", "subscription_update_confirm"),
            ("card", "payment_method_update"),
            ("manage", None),
        ):
            r = await c.post(f"{url}/portal", json={"action": action})
            assert r.status_code == 200, r.text
            sent = fake.sent("POST", "billing_portal/sessions")[-1]
            assert sent.get("flow_data[type]") == flow and sent["customer"] == customer

        # Archiving would hide a workspace that keeps being charged.
        r = await c.post(f"/api/workspaces/{ws}/archive")
        assert r.status_code == 409 and "Cancel it" in r.json()["detail"]
        sub["cancel_at_period_end"] = True
        await _event(c, "customer.subscription.updated", sub)
        b = (await c.get(url)).json()
        assert b["plan"]["name"] == "pro"  # until the paid time ends
        assert b["subscription"]["ends_at"] == b["subscription"]["period_end"]
        assert (await c.post(f"/api/workspaces/{ws}/archive")).status_code == 200
        await c.post(f"/api/workspaces/{ws}/restore")

        sub["status"] = "canceled"
        # A late "updated" event with old contents still ends at Stripe's current state.
        await _event(c, "customer.subscription.updated", {**sub, "status": "active"})
        b = (await c.get(url)).json()
        assert b["plan"]["name"] == "free" and b["subscription"] is None


@pytest.mark.usefixtures("database")
async def test_checkout_finds_a_payment_the_app_missed(fake):
    async with user_client() as c:
        _use(c, fake)
        ws = await seed_metrics(c)
        url = f"/api/workspaces/{ws}/billing"
        await c.post(f"{url}/checkout", json={"interval": "month"})
        customer = fake.sent("POST", "checkout/sessions")[0]["customer"]
        fake.subscription(ws, customer=customer)
        assert (await c.post(f"{url}/checkout", json={"interval": "month"})).status_code == 409
        assert (await c.get(url)).json()["plan"]["name"] == "pro"


@pytest.mark.usefixtures("database")
async def test_webhook_refuses_and_ignores(fake):
    async with user_client() as c:
        _use(c, fake)
        ws = await seed_metrics(c)
        sub = fake.subscription(ws)
        r = await c.post("/billing/stripe/webhook", content=b"{}")
        assert r.status_code == 400
        # The other mode's events, other products, unknown workspaces: accepted, no effect.
        assert (await _event(c, "customer.subscription.created", sub, True)).status_code == 200
        foreign = fake.subscription(ws)
        foreign["metadata"] = {"workspace_id": str(ws)}
        gone = fake.subscription(uuid.uuid4())
        for s in (foreign, gone):
            assert (await _event(c, "customer.subscription.created", s)).status_code == 200
        assert await service.current(ws) is None
        # Stripe cannot be read right now: an error, so Stripe sends the event again.
        r = await _event(c, "customer.subscription.created", {"id": "sub_missing"})
        assert r.status_code == 503


@pytest.mark.usefixtures("database")
async def test_only_owners_and_admins_pay(fake):
    async with user_client() as c, user_client() as member:
        _use(c, fake)
        _use(member, fake)
        ws = await seed_metrics(c)
        await seed_metrics(member)
        await _add_member(await _org_of(ws), ws, await _me(member), WorkspaceRole.MANAGER)
        url = f"/api/workspaces/{ws}/billing"
        b = (await member.get(url)).json()
        assert not b["can_manage"] and b["plan"]["name"] == "free"
        for path, body in (("checkout", {"interval": "month"}), ("portal", {}), ("refresh", {})):
            assert (await member.post(f"{url}/{path}", json=body)).status_code == 403
        assert not fake.calls


@pytest.mark.usefixtures("database")
async def test_billing_off_changes_nothing(cfg):
    cfg(billing_access="")
    async with user_client() as c:
        ws = await seed_metrics(c)
        b = (await c.get(f"/api/workspaces/{ws}/billing")).json()
        assert b["plan"]["name"] == "off" and not b["can_pay"] and b["subscription"] is None
        r = await c.post(f"/api/workspaces/{ws}/billing/checkout", json={"interval": "month"})
        assert r.status_code == 409


async def test_setup_creates_what_the_app_needs_once(cfg, monkeypatch):
    monkeypatch.setattr(get_settings(), "app_base_url", "https://app.example.com")
    fake, said = FakeStripe(), []
    client = httpx.AsyncClient(transport=httpx.MockTransport(fake.handle))
    await setup(StripeGateway(get_settings(), client), said.append)
    amounts = {d["lookup_key"]: d["unit_amount"] for d in fake.sent("POST", "prices")}
    assert amounts == {"getmatics_pro_monthly": "1999", "getmatics_pro_annual": "17988"}
    assert {d["tax_behavior"] for d in fake.sent("POST", "prices")} == {"exclusive"}
    assert fake.sent("POST", "products")[0]["tax_code"] == "txcd_10103001"
    assert said[-1] == "STRIPE_WEBHOOK_SECRET=whsec_new"


async def test_setup_again_adds_what_managed_payments_needs(cfg):
    fake = FakeStripe()
    client = httpx.AsyncClient(transport=httpx.MockTransport(fake.handle))
    product = fake.add("products", "getmatics_pro", tax_code=None)
    for interval, key in stripe_module.LOOKUP_KEYS.items():
        fake.add(
            "prices",
            f"price_{interval}",
            lookup_key=key,
            unit_amount=stripe_module.PRICES[interval],
            currency="usd",
            tax_behavior="unspecified",
        )
    await setup(StripeGateway(get_settings(), client), lambda _: None)
    assert product["tax_code"] == "txcd_10103001"
    assert fake.objects["prices/price_year"]["tax_behavior"] == "exclusive"
    assert not fake.sent("POST", "prices")
    # A code chosen in the Dashboard stays, and nothing is sent twice.
    product["tax_code"] = "txcd_10000000"
    await setup(StripeGateway(get_settings(), client), lambda _: None)
    assert len(fake.sent("POST", "products/getmatics_pro")) == 1
    assert len(fake.sent("POST", "prices/price_year")) == 1
