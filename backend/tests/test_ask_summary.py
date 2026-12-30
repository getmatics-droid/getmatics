"""Page intelligence summaries (metrics/summary.py) and in-app questions (ask.py)."""

from __future__ import annotations

import json

import httpx
import pytest
from test_insights import _insights
from test_insights_v2 import _camp, _inp, _t
from test_metrics import _user_id, client, seed_metrics  # noqa: F401

from getmatics import ask
from getmatics.config import get_settings
from getmatics.metrics import insights

BUSINESS = ("revenue", "sales", "orders", "profit")


def _store(net=12000.0, prev_net=10000.0, orders=200, profit=None, roas=4.0):
    totals = {
        "orders": orders,
        "gross_sales": 13000.0,
        "discounts": 500.0,
        "refunds": 500.0,
        "net_sales": net,
        "average_order_value": 62.5,
        "units": 300,
        "customers": 180,
        "new_customers": 120,
        "returning_customers": 60,
        "returning_order_share": 0.3,
        "shipping": 0.0,
        "tax": 0.0,
        "product_cost": None,
        "cost_coverage": 0.4,
    }
    prev = {**totals, "net_sales": prev_net, "average_order_value": 60.0, "orders": 170}
    return {
        "currency": "USD",
        "costs_known": profit is not None,
        "period": {
            "totals": totals,
            "previous": prev,
            "blended": {"ad_spend": 3000.0, "total_roas": roas, "estimated_profit": profit},
            "previous_blended": {},
            "daily": [],
            "top_products": [
                {"product": "Trail Tent 2P", "net_sales": 4800.0, "units": 40, "orders": 38}
            ],
            "profitable_products": [],
        },
        "warnings": [],
        **{
            k: {
                "start": "2026-09-01",
                "end": "2026-09-30",
                "previous_start": "2026-08-01",
                "previous_end": "2026-08-31",
                "totals": totals,
                "previous": prev,
            }
            for k in ("last_month", "month_to_date", "last_7_days")
        },
    }


def _ads_inp(**kw):
    totals = _t(
        cost=(1000, 10.0), conversions=40, conversions_value=(4000, -5.0), roas=4, clicks=900
    )
    camps = [
        _camp(1, 600, 35, 3600, campaign="Search – Brand"),
        _camp(2, 250, 0, 0, clicks=200, campaign="Display – Prospecting"),
        _camp(3, 150, 5, 400, campaign="Shopping – Tents"),
    ]
    return _inp(totals, camps, **kw)


def test_advertising_summary_leads_with_spend_at_issue():
    out = insights.build(_ads_inp())
    s = out["summaries"]["advertising"]
    assert s["status"] == "ok" and s["tone"] == "bad"
    assert s["headline"] == "$250.00 spent with no conversions."
    assert "Display – Prospecting took 25% of spend" in s["body"]
    assert s["highlight"]["label"] == "Spend at issue"
    assert s["rows"][0] == {
        "label": "Display – Prospecting",
        "value": "$250.00",
        "tab": "campaigns",
    }
    text = (s["headline"] + s["body"]).lower()
    assert not any(w in text for w in BUSINESS)  # Google Ads figures are not sales


def test_advertising_summary_when_nothing_crossed_thresholds():
    totals = _t(cost=1000, conversions=40, conversions_value=4000, roas=4, clicks=900)
    out = insights.build(_inp(totals, [_camp(1, 1000, 40, 4000, campaign="Only")]))
    s = out["summaries"]["advertising"]
    assert s["headline"].startswith("ROAS 4.00x on $1,000")
    assert s["highlight"]["label"] == "Conversion value" and s["tone"] == "good"


def test_sales_summary_needs_shopify_and_uses_store_figures():
    out = insights.build(_ads_inp())
    assert out["summaries"]["sales"]["status"] == "needs_source"
    assert out["summaries"]["sales"]["action"] == {"tab": "data"}

    out = insights.build(_ads_inp(connected=["google_ads", "shopify"], store=_store()))
    s = out["summaries"]["sales"]
    assert s["headline"] == "$12,000 in net sales from 200 orders, up 20% on the previous period."
    assert "Trail Tent 2P brought 40% of net sales." in s["body"]
    # Profit is not estimated without product costs: total ROAS instead, never zero.
    assert s["highlight"]["label"] == "Total ROAS" and s["highlight"]["value"] == "4.00x"
    out = insights.build(_ads_inp(connected=["google_ads", "shopify"], store=_store(profit=2500.0)))
    assert out["summaries"]["sales"]["highlight"]["label"] == "Estimated profit"
    assert "other costs not included" in out["summaries"]["sales"]["highlight"]["note"]


def test_overview_combines_store_and_ads():
    out = insights.build(_ads_inp(connected=["google_ads", "shopify"], store=_store()))
    s = out["summaries"]["overview"]
    assert s["headline"].startswith("$12,000 in net sales")
    assert "total ROAS 4.00x" in s["body"] and "$250.00 of ad spend needs a look" in s["body"]
    labels = [r["label"] for r in s["rows"]]
    assert "Ad spend" in labels and len(labels) <= 3
    # Without a store, the overview is the advertising read.
    out = insights.build(_ads_inp())
    assert out["summaries"]["overview"]["headline"] == out["summaries"]["advertising"]["headline"]


def test_no_data_and_mixed_currency():
    base = _inp(None, [], mixed_currency=True)
    out = insights.build(base)
    assert out["summaries"]["advertising"]["status"] == "mixed_currency"
    out = insights.build(_inp(None, [], last_activity="2026-08-20"))
    s = out["summaries"]["advertising"]
    assert s["status"] == "no_data" and "2026-08-20" in s["body"]
    assert out["summaries"]["overview"]["status"] == "no_data"


def test_match_finds_the_built_in_question():
    qs = [
        {"question": "How much did I spend on Google Ads last month?", "answer": "a"},
        {"question": "Which campaigns are wasting money?", "answer": "b"},
        {"question": "What are my best-selling products?", "answer": "c"},
    ]
    best, score = ask.match("which campaign is wasting my money", qs)
    assert best["answer"] == "b" and score >= ask.MATCH_MIN
    best, score = ask.match("top selling product?", qs)
    assert best["answer"] == "c"
    assert ask.match("hello", qs)[1] < ask.SUGGEST_MIN


def test_digest_has_figures_but_no_customer_data():
    inp = _ads_inp(connected=["google_ads", "shopify"], store=_store())
    d = ask.digest(inp, insights.build(inp), "sales")
    blob = json.dumps(d, ensure_ascii=False)
    assert d["page_open"] == "sales" and d["store"]["period_totals"]["net_sales"] == 12000.0
    assert "Display – Prospecting" in blob and "email" not in blob.lower()


async def test_gemini_request_and_answer_parsing(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["key"] = request.headers["x-goog-api-key"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [{"text": "thinking", "thought": True}, {"text": "Answer."}]
                        }
                    }
                ]
            },
        )

    monkeypatch.setenv("GEMINI_API_KEY", "k-test")
    get_settings.cache_clear()
    try:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            text = await ask.gemini("Why?", {"a": 1}, http=http)
    finally:
        monkeypatch.delenv("GEMINI_API_KEY")
        get_settings.cache_clear()
    assert text == "Answer."
    assert seen["url"].endswith("/v1beta/models/gemini-3.1-flash-lite:generateContent")
    assert seen["key"] == "k-test"
    assert "Never" in seen["body"]["systemInstruction"]["parts"][0]["text"]
    assert seen["body"]["contents"][0]["parts"][1]["text"] == "QUESTION:\nWhy?"


@pytest.mark.usefixtures("database")
async def test_ask_endpoint_built_in_then_ai_with_daily_limit(client, monkeypatch):  # noqa: F811
    ws = await seed_metrics(client)
    url = f"/api/workspaces/{ws}/ask"
    body = {
        "question": "Which campaigns are wasting money?",
        "start": "2026-09-01",
        "end": "2026-09-30",
        "account": ["111-000-0011"],
    }
    r = await client.post(url, json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["source"] == "built_in" and "$300" in out["answer"]
    assert "Claude" in out["deeper"] and out["remaining_today"] is None
    r = await client.post(url, json={**body, "question": "Write me a poem about llamas"})
    assert r.json()["source"] == "none" and r.json()["suggestions"]

    async def fake(question, data, http=None):
        assert data["google_ads"]["campaigns"][0]["campaign"]
        return "From AI."

    monkeypatch.setenv("GEMINI_API_KEY", "k-test")
    monkeypatch.setenv("ASK_DAILY_LIMIT_PER_WORKSPACE", "1")
    monkeypatch.setattr(ask, "gemini", fake)
    get_settings.cache_clear()
    ask._usage.clear()
    try:
        r = await client.post(url, json=body)
        assert r.json()["source"] == "ai" and r.json()["answer"] == "From AI."
        assert r.json()["remaining_today"] == 0
        # Over the limit: the built-in answer, with a note.
        r = await client.post(url, json=body)
        assert r.json()["source"] == "built_in" and "used up" in r.json()["notes"][0]
        st = (await client.get(url)).json()
        assert st == {"ai": True, "remaining_today": 0, "deeper": ask.DEEPER, "credits": None}
    finally:
        monkeypatch.delenv("GEMINI_API_KEY")
        get_settings.cache_clear()
        ask._usage.clear()
    r = await client.post(url, json={**body, "question": "x" * 501})
    assert r.status_code == 422


@pytest.mark.usefixtures("database")
async def test_seeded_summaries(client):  # noqa: F811
    ws = await seed_metrics(client)
    out, _ = await _insights(client, ws)
    s = out["summaries"]
    assert s["advertising"]["headline"] == "$300.00 spent with no conversions."
    assert s["sales"]["status"] == "needs_source"
    assert s["overview"]["headline"] == s["advertising"]["headline"]
    assert await _user_id(client)


def test_picking_one_platform_leaves_the_store_out_of_the_overview():
    kw = {"connected": ["google_ads", "meta_ads", "shopify"], "store": _store()}
    # All ad platforms: the whole business, as before.
    s = insights.build(_ads_inp(**kw, ad_platforms=["google_ads", "meta_ads"]))["summaries"]
    assert s["overview"]["headline"].startswith("$12,000 in net sales")

    inp = _ads_inp(**kw, ad_platforms=["meta_ads"], platform="meta_ads")
    s = insights.build(inp)["summaries"]
    assert s["overview"]["headline"] == s["advertising"]["headline"]
    text = (s["overview"]["headline"] + s["overview"]["body"]).lower()
    assert not any(w in text for w in BUSINESS) and "google" not in text
    assert s["overview"]["highlight"]["label"] == "Spend at issue"

    inp = _inp(None, [], **kw, ad_platforms=["meta_ads"], platform="meta_ads")
    s = insights.build(inp)["summaries"]
    assert s["overview"]["status"] == "no_data"
    assert s["overview"]["headline"] == "No Meta Ads activity in this period."


async def test_chat_sends_earlier_ai_turns_only(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(
            200, json={"candidates": [{"content": {"parts": [{"text": "Because of X."}]}}]}
        )

    turns = [
        ask.Turn(question="Which campaigns waste money?", answer="Display.", source="ai"),
        ask.Turn(question="Best products?", answer="Tents, Meta spend $99", source="built_in"),
        ask.Turn(question="How is Facebook doing?", answer="Not included.", source="ai"),
    ]
    kept = ask.history_for_ai(turns)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        await ask.gemini("Why?", {"a": 1}, http=http, chat=True, history=kept)
    assert [c["role"] for c in seen["contents"]] == ["user", "model", "user"]
    assert "$99" not in json.dumps(seen) and "Facebook" not in json.dumps(seen["contents"])
    assert "conversation" in seen["systemInstruction"]["parts"][0]["text"]


@pytest.mark.usefixtures("database")
async def test_chat_page_passes_history_through_the_endpoint(client, monkeypatch):  # noqa: F811
    ws = await seed_metrics(client)
    seen = {}

    async def fake(question, data, http=None, chat=False, history=None):
        seen.update(chat=chat, history=history, page=data["page_open"])
        return "Follow-up answer."

    monkeypatch.setenv("GEMINI_API_KEY", "k-test")
    monkeypatch.setattr(ask, "gemini", fake)
    get_settings.cache_clear()
    ask._usage.clear()
    turn = {"question": "Which campaigns waste money?", "answer": "Display.", "source": "ai"}
    body = {
        "question": "Why is that?",
        "page": "chat",
        "start": "2026-09-01",
        "end": "2026-09-30",
        "account": ["111-000-0011"],
        "history": [turn],
    }
    try:
        r = await client.post(f"/api/workspaces/{ws}/ask", json=body)
        assert r.status_code == 200, r.text
        assert r.json()["answer"] == "Follow-up answer."
        assert seen["chat"] and seen["page"] == "chat"
        assert [t.question for t in seen["history"]] == [turn["question"]]
        r = await client.post(f"/api/workspaces/{ws}/ask", json={**body, "history": [turn] * 7})
        assert r.status_code == 422
    finally:
        monkeypatch.delenv("GEMINI_API_KEY")
        get_settings.cache_clear()
        ask._usage.clear()


def test_profit_answers_name_what_is_included_and_stay_out_of_the_ai_digest():
    store = _store(profit=1321.0)
    store["period"]["totals"]["product_cost"] = 4000.0
    store["period"]["blended"]["estimated_margin"] = 0.11
    store["period"]["profit"] = {
        "status": "ok",
        "basis": "after product cost, ad spend and shipping; payment fees not included",
        "lines": [
            {"key": "product_cost", "amount": -4000.0},
            {"key": "shipping_income", "amount": 1000.0},
            {"key": "shipping_cost", "amount": -1600.0},
        ],
    }
    inp = _ads_inp(connected=["google_ads", "product_costs", "shopify"], store=store)
    out = insights.build(inp)
    q = next(q for q in out["questions"] if q["id"] == "profit")
    assert "minus $600.00 for the costs you entered" in q["answer"]
    assert "payment fees not included" in q["answer"]
    assert "payment fees not included" in out["summaries"]["sales"]["highlight"]["note"]
    d = ask.digest(inp, out, "overview")
    assert d["store"]["profit_basis"] == store["period"]["profit"]["basis"]
    assert "costs you entered" not in json.dumps(d) and "shipping_cost" not in json.dumps(d)
