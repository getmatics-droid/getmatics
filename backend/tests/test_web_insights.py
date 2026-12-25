"""Website data in the summaries and in-app questions (metrics/web_insights.py): why
sales changed, the website answers, and nothing from Google Analytics or Search Console
in what is sent to Gemini."""

from __future__ import annotations

import copy
import json
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import text
from test_ask_summary import _ads_inp, _store
from test_google_web import (  # noqa: F401
    PROPERTY,
    SITE,
    _connect,
    _new_workspace,
    _sync_until_idle,
    client,
    web,
)
from test_insights_v2 import _inp

from getmatics import ask
from getmatics.config import get_settings
from getmatics.db import system_session
from getmatics.integrations.models import Integration, IntegrationStatus
from getmatics.integrations.shopify import models as sm
from getmatics.metrics import insights, web_insights


def _ga(now=8000, before=10000, **kw):
    def totals(n):
        return {
            "sessions": n,
            "engaged_sessions": int(n * 0.6),
            "engagement_rate": 0.6,
            "new_users": int(n * 0.5),
            "key_events": 77.0,
            "revenue": 1000.0,
            "transactions": 10,
            "days": 30,
        }

    def ch(name, a, b, rev):
        return {
            "name": name,
            "sessions": a,
            "previous_sessions": b,
            "transactions": 5,
            "revenue": rev,
        }

    return {
        "name": "Zebra property",
        "currency": "USD",
        "totals": totals(now),
        "previous": totals(before),
        "channels": [
            ch("Organic Search", now - 3000, before - 3000, 750.0),
            ch("Paid Search", 3000, 3000, 250.0),
        ],
        "landing_pages": [
            {"name": "/zebra", "sessions": 500, "key_events": 5.0, "key_events_per_session": 0.01},
            {"name": "/best", "sessions": 100, "key_events": 9.0, "key_events_per_session": 0.09},
        ],
        "not_comparable": None,
        **kw,
    }


def _gsc(clicks=700, before=1000, impressions=7000, before_impressions=10000):
    return {
        "name": "zebra.example",
        "start": "2026-09-01",
        "end": "2026-09-28",
        "totals": {"clicks": clicks, "impressions": impressions, "ctr": 0.1, "position": 8.4},
        "previous": {
            "clicks": before,
            "impressions": before_impressions,
            "ctr": 0.1,
            "position": 7.1,
        },
        "queries": [{"name": "zebra tents", "clicks": 90, "impressions": 900, "position": 3.2}],
        "not_comparable": None,
    }


def _site(ga=None, gsc=None, **kw):
    return {
        "ga": ga,
        "gsc": gsc,
        "properties": 1 if ga else 0,
        "sites": 1 if gsc else 0,
        "not_explained": None,
        **kw,
    }


def _with(site, net=(8000.0, 10000.0), orders=(160, 200)):
    store = _store(net=net[0], prev_net=net[1], orders=orders[0])
    store["period"]["previous"]["orders"] = orders[1]
    connected = ["google_ads", "shopify"]
    connected += ["google_analytics"] if site["ga"] else []
    connected += ["search_console"] if site["gsc"] else []
    return _ads_inp(connected=connected, store=store, website=site)


def _q(inp, qid):
    return next(q for q in insights.build(inp)["questions"] if q["id"] == qid)


def test_a_drop_from_fewer_visitors():
    inp = _with(_site(_ga(), _gsc()))
    d = web_insights.diagnose(inp)
    assert d["main"] == "visits" and d["mostly"]
    # The effects add up to the change in sales.
    assert sum(p["effect"] for p in d["parts"].values()) == pytest.approx(-2000)
    assert d["parts"]["visits"]["effect"] == pytest.approx(-2000)

    a = _q(inp, "sales_change_reason")
    assert a["status"] == "answered" and a["priority"] == "warning"
    assert a["answer"].startswith("Most of the drop comes from fewer visitors. Net sales fell 20%")
    assert "website visits fell 20% (10,000 to 8,000)" in a["answer"]
    assert "orders per 100 visits held steady" in a["answer"]
    assert "Organic Search lost the most visits (7,000 to 5,000)" in a["answer"]
    assert "Google Search clicks fell 30%" in a["answer"]
    assert a["details"][0]["value"] == "-$2,000"

    s = insights.build(inp)["summaries"]
    for page in ("sales", "overview"):
        assert "Most of the drop comes from fewer visitors" in s[page]["body"], page
    assert {"label": "Website visits", "value": "8,000", "tab": "website"} in s["sales"]["rows"]


def test_a_drop_from_fewer_visitors_buying():
    inp = _with(_site(_ga(11000, 10000)), net=(5500.0, 11000.0), orders=(110, 220))
    d = web_insights.diagnose(inp)
    assert d["main"] == "rate" and d["parts"]["visits"]["effect"] > 0 and not d["chance"]
    assert sum(p["effect"] for p in d["parts"].values()) == pytest.approx(-5500)
    a = _q(inp, "sales_change_reason")["answer"]
    assert a.startswith("Most of the drop comes from fewer visitors buying.")
    assert "orders per 100 visits fell 55% (2.20 to 1.00)" in a
    assert "The extra visits came mostly from Organic Search." in a and "checkout" in a


def test_other_reasons_and_directions():
    small = web_insights.diagnose(_with(_site(_ga(10000, 10000)), (8000.0, 10000.0), (200, 200)))
    assert small["main"] == "order_value"
    rise = _with(_site(_ga(12000, 10000)), (12000.0, 10000.0), (240, 200))
    assert _q(rise, "sales_change_reason")["answer"].startswith(
        "Most of the rise comes from more visitors."
    )
    mixed = web_insights.diagnose(_with(_site(_ga(9000, 10000)), (8100.0, 10000.0), (162, 200)))
    assert mixed["main"] in ("visits", "rate") and not mixed["mostly"]
    flat = _with(_site(_ga(8000, 10000)), (10000.0, 10000.0), (200, 200))
    assert web_insights.diagnose(flat)["main"] is None
    assert _q(flat, "sales_change_reason")["answer"].startswith("Net sales are about the same")
    assert "comes from" not in insights.build(flat)["summaries"]["sales"]["body"]


def test_no_reason_without_firm_evidence():
    # A few orders fewer on the same visits can be chance: the answer says so and the
    # summary stays quiet.
    inp = _with(_site(_ga(10000, 10000)), (1800.0, 2000.0), (36, 40))
    assert "can also be chance" in _q(inp, "sales_change_reason")["answer"]
    assert "drop" not in insights.build(inp)["summaries"]["sales"]["body"]
    few = _with(_site(_ga()), (500.0, 1000.0), (10, 20))
    assert "too few orders" in _q(few, "sales_change_reason")["answer"]
    gap = _with(_site(_ga(), not_explained="Google Analytics recorded no visits on 9 of 30 days"))
    a = _q(gap, "sales_change_reason")["answer"]
    assert "can't tell yet" in a and "no visits on 9 of 30 days" in a
    assert "drop" not in insights.build(gap)["summaries"]["sales"]["body"]
    # Without Google Analytics nothing is said, and the question asks to connect it.
    inp = _with(_site(None, _gsc()))
    assert web_insights.diagnose(inp) is None
    q = _q(inp, "sales_change_reason")
    assert q["status"] == "unavailable" and q["missing"] == ["google_analytics"]


def test_website_answers_and_summary():
    inp = _with(_site(_ga(), _gsc()))
    assert _q(inp, "website_traffic")["answer"].startswith("8,000 website visits, down 20%")
    assert _q(inp, "traffic_sources")["answer"].startswith("Organic Search brought the most")
    assert "/best gets the most key events per visit" in _q(inp, "landing_pages")["answer"]
    assert "not verified sales" in _q(inp, "organic_revenue")["answer"]
    assert "zebra tents" in _q(inp, "organic_keywords")["answer"]
    assert _q(inp, "organic_trend")["answer"].startswith("No: clicks from Google Search fell 30%")
    assert "data up to 2026-09-28" in _q(inp, "organic_traffic")["answer"]
    s = insights.build(inp)["summaries"]["website"]
    assert s["headline"] == "8,000 website visits, down 20% on the previous period."
    assert s["tone"] == "warn" and len(s["rows"]) == 3

    # Not comparable (history still importing): figures without a change.
    ga = _ga(not_comparable="Google Analytics is imported only from 2026-09-01")
    inp = _with(_site(ga))
    assert "down" not in _q(inp, "website_traffic")["answer"]
    assert insights.build(inp)["summaries"]["website"]["tone"] == "neutral"


def test_website_only_workspace_and_one_platform():
    only = _inp(None, [], connected=["google_analytics"], website=_site(_ga()))
    out = insights.build(only)
    assert out["summaries"]["overview"]["headline"].startswith("8,000 website visits")
    assert out["summaries"]["overview"]["page"] == "overview"
    assert {q["id"] for q in out["questions"]} == {
        "website_traffic",
        "traffic_sources",
        "landing_pages",
        "organic_revenue",
    }
    assert insights.build(_inp(None, []))["summaries"]["website"]["status"] == "needs_source"
    # One ad platform picked: its own figures only.
    inp = {**_with(_site(_ga())), "platform": "google_ads", "ad_platforms": ["google_ads"]}
    s = insights.build(inp)["summaries"]["overview"]
    assert "visit" not in (s["headline"] + s["body"]).lower()


def test_when_google_analytics_periods_can_be_compared():
    now = datetime(2026, 12, 25, 12, tzinfo=UTC)
    today = date(2026, 12, 25)

    def why(end, days, synced_hours_ago=3.0, measured=None, since=date(2026, 1, 1)):
        start = end - timedelta(days=days - 1)
        p = {
            "imported_from": since,
            "last_synced_at": now - timedelta(hours=synced_hours_ago),
            "time_zone": "America/New_York",
            "totals": {"days": days if measured is None else measured},
            "previous": {"days": days},
        }
        return web_insights._ga_not_comparable(p, start, end, start - timedelta(days=days), now)

    # The Sales page's periods end today; imports run every six hours.
    assert why(today, 30) is None and why(today, 7) is None and why(today, 30, 6) is None
    assert why(today - timedelta(days=1), 30) is None
    assert "whole period" in why(today, 1) and "whole period" in why(today, 30, 30)
    assert "no visits on 9 of 30 days" in why(today, 30, measured=21)
    assert why(today, 7, measured=6) is None
    assert "imported only from 2026-12-01" in why(today, 30, since=date(2026, 12, 1))


@pytest.mark.parametrize(
    ("question", "qid"),
    [
        ("Why did my sales drop?", "sales_change_reason"),
        ("why are orders down this month", "sales_change_reason"),
        ("Are fewer visitors buying?", "sales_change_reason"),
        ("How much traffic did my website get?", "website_traffic"),
        ("where do my visitors come from", "traffic_sources"),
        ("Which landing pages perform best?", "landing_pages"),
        ("Is my organic traffic increasing?", "organic_trend"),
        ("top organic keywords", "organic_keywords"),
        ("Which campaigns are wasting money?", None),
        ("Which keywords should I investigate?", None),
        ("Which campaigns bring the most traffic?", None),
        ("Why did my ad spend go up while sales fell?", None),
        ("What are my best-selling products?", None),
        ("What is my average order value?", None),
        ("How did this month compare with last month?", None),
    ],
)
def test_intent(question, qid):
    assert web_insights.intent(question) == qid


def test_every_website_question_is_recognised():
    for q in insights.QUESTIONS:
        if q["id"] in web_insights.ANSWERED:
            assert web_insights.intent(q["question"]) == q["id"], q["question"]
        else:
            assert web_insights.intent(q["question"]) is None, q["question"]


async def test_website_figures_never_reach_gemini(monkeypatch):
    inp = _with(_site(_ga(8123, 10456), _gsc(713, 1019)))
    before = copy.deepcopy(inp)
    res = insights.build(inp)
    sent = []

    async def fake(question, data, http=None):
        sent.append(json.dumps(data, default=str, ensure_ascii=False))
        return "From AI."

    monkeypatch.setattr(ask, "gemini", fake)
    monkeypatch.setattr(get_settings(), "gemini_api_key", type(get_settings().gemini_api_key)("k"))
    ws = uuid.uuid4()

    async def go(q):
        return await ask.answer(inp, res, ask.AskIn(question=q), ws)

    # Website questions: answered without a model.
    for q in ("Why did my sales drop?", "How many visitors did we get?", "top organic keywords"):
        out = await go(q)
        assert out["source"] == "built_in" and out["answer"], q
    assert not sent and ask.remaining(ws) == get_settings().ask_daily_limit_per_workspace

    # Other questions go to Gemini, without a trace of the website figures.
    for q in ("Which campaigns are wasting money?", "Give me a business overview"):
        assert (await go(q))["source"] == "ai"
    assert len(sent) == 2
    for blob in sent:
        for secret in ("8,123", "8123", "10,456", "713", "1,019", "zebra", "Zebra", "Organic"):
            assert secret not in blob, secret
        assert "google_analytics" not in blob and "search_console" not in blob
        assert "website visits" not in blob
    assert inp == before
    # The same when the caller already prepared separate figures (Meta connected).
    await ask.answer(inp, res, ask.AskIn(question="Business overview?"), ws, (inp, res))
    assert "8,123" not in sent[-1] and "Zebra" not in sent[-1]

    # Nothing to answer it with: say where the figures are, don't ask Gemini.
    only_gsc = _with(_site(None, _gsc()))
    out = await ask.answer(
        only_gsc,
        insights.build(only_gsc),
        ask.AskIn(question="What is the bounce rate of my website?"),
        ws,
    )
    assert out["source"] == "none" and out["notes"] == [ask.WEBSITE_LEFT_OUT]
    assert len(sent) == 3


@pytest.mark.usefixtures("database")
async def test_gathered_from_the_database(client, web):  # noqa: F811
    """Synced Google data and Shopify orders: the store sold less on the same visits."""
    ws = await _new_workspace(client)
    for product, ext in (("analytics", PROPERTY), ("search_console", SITE)):
        await _connect(client, web, ws, product)
        state = (await client.get(f"/api/workspaces/{ws}/web-sources")).json()
        login = next(x["id"] for x in state["logins"] if x["product"] == product)
        r = await client.post(
            f"/api/workspaces/{ws}/web-sources",
            json={"product": product, "login_id": login, "external_id": ext, "history_months": 2},
        )
        assert r.status_code == 200, r.text
    await _sync_until_idle(web)

    end = datetime.now(UTC).date() - timedelta(days=1)
    start = end - timedelta(days=9)
    params = {"start": str(start), "end": str(end)}
    url = f"/api/workspaces/{ws}/metrics/insights"
    out = (await client.get(url, params=params)).json()
    # Website data alone: the overview is about the site.
    assert out["summaries"]["overview"]["headline"].startswith("1,000 website visits")
    assert "100 clicks" in out["summaries"]["website"]["body"]

    async with system_session() as s:
        org = (await s.get(Integration, uuid.UUID(login))).organization_id
        integration = Integration(
            organization_id=org, provider="shopify", status=IntegrationStatus.CONNECTED
        )
        s.add(integration)
        await s.flush()
        store = sm.ShopifyStore(
            organization_id=org,
            workspace_id=uuid.UUID(ws),
            integration_id=integration.id,
            shop_domain=f"{uuid.uuid4().hex}.myshopify.com",
            client_id="test",
            currency_code="USD",
            history_done=True,
        )
        s.add(store)
        await s.flush()
        n = 0
        at = datetime.now(UTC)

        def orders(day: date, count: int, source="web"):
            nonlocal n
            for _ in range(count):
                n += 1
                yield {
                    "workspace_id": uuid.UUID(ws),
                    "store_id": store.id,
                    "order_id": n,
                    "order_date": day,
                    **dict.fromkeys(("created_at", "processed_at", "updated_at"), at),
                    "source_name": source,
                    "subtotal": 50,
                }

        rows = [o for i in range(10) for o in orders(end - timedelta(days=i), 4)]
        rows += [o for i in range(10, 20) for o in orders(end - timedelta(days=i), 10)]
        await s.execute(sm.orders.insert(), rows)
        await s.commit()

    out = (await client.get(url, params=params)).json()
    q = next(q for q in out["questions"] if q["id"] == "sales_change_reason")
    assert q["answer"].startswith("Most of the drop comes from fewer visitors buying."), q
    assert "orders per 100 visits fell 60% (10.0 to 4.00)" in q["answer"]
    assert "fewer visitors buying" in out["summaries"]["sales"]["body"]

    r = await client.post(
        f"/api/workspaces/{ws}/ask", json={**params, "question": "Why did my sales drop?"}
    )
    assert r.json()["source"] == "built_in" and "fewer visitors buying" in r.json()["answer"]

    # Search Console two days behind: compared with the same number of days before.
    async with system_session() as s:
        await s.execute(
            text("DELETE FROM gsc_daily WHERE workspace_id = :w AND day > :d"),
            {"w": ws, "d": end - timedelta(days=2)},
        )
        await s.commit()
    site = (await client.get(f"/api/workspaces/{ws}/website", params=params)).json()
    site = site["search"]["sites"][0]
    assert site["totals"]["clicks"] == site["previous"]["clicks"] == 80

    # Many orders from the till: visits can't explain them.
    async with system_session() as s:
        await s.execute(sm.orders.insert(), list(orders(end, 40, "pos")))
        await s.commit()
    out = (await client.get(url, params=params)).json()
    q = next(q for q in out["questions"] if q["id"] == "sales_change_reason")
    assert "nly 50% of orders were placed in the online store" in q["answer"]
