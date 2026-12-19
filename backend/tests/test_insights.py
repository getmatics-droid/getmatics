"""Insights: rule-based flags, recommendations and question availability, on the
hand-made data from test_metrics (USD account: "Brand Search" ROAS 10x with budget
lost to impression share, "PMax All" spending $300 with no conversions)."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
from datetime import date

import pytest
from test_metrics import D0, D1, _user_id, client, seed_metrics  # noqa: F401

from getmatics.db import tenant_session
from getmatics.metrics import geo, insights, service

pytestmark = pytest.mark.usefixtures("database")
TODAY = date(2026, 10, 2)  # last month = September, the seeded month


@pytest.fixture
async def ws(client):  # noqa: F811
    return await seed_metrics(client)


async def _insights(client, ws, accounts=("111-000-0011",), start=D0, end=D1):  # noqa: F811
    uid = await _user_id(client)
    async with tenant_session(uid) as s:
        scope = await service.resolve(s, ws, start, end, list(accounts) if accounts else None)
        return await insights.insights(s, scope, today=TODAY), await insights.gather(
            s, scope, today=TODAY
        )


async def test_flags_wasting_and_top_campaigns(client, ws):  # noqa: F811
    out, _ = await _insights(client, ws)
    assert out["status"] == "ok" and out["currency"] == "USD"
    h = out["headline"]
    assert h["cost"] == 450 and h["conversions"] == 30 and h["value_tracking"]
    assert h["spend_without_conversions"] == 300
    assert round(h["spend_without_conversions_share"], 3) == 0.667
    assert h["estimated_excess"] == 0 and "$300" in h["summary"]
    # 30 conversions >= the default minimum of 15; no targets, so judged on average.
    assert out["sample"]["enough"] and out["judged_against"] == "account_average"

    wasting = out["campaigns"]["wasting"]
    assert [c["campaign"] for c in wasting] == ["PMax All"]
    assert wasting[0]["issue"] == "no_conversions" and "no conversions" in wasting[0]["reasons"][0]
    top = out["campaigns"]["top"]
    assert [c["campaign"] for c in top] == ["Brand Search"] and top[0]["budget_limited"]
    assert top[0]["label"] == "Best relative performer"

    ids = [a["id"] for a in out["alerts"]]
    assert "spend_without_conversions" in ids and "budget_limited" in ids
    a = next(a for a in out["alerts"] if a["id"] == "spend_without_conversions")
    assert a["impact"]["kind"] == "observed_spend"
    assert "Not a guaranteed saving" in a["impact"]["text"]
    assert out["metric_flags"]["cost"]["severity"] == a["severity"]

    recs = {r["id"]: r for r in out["recommendations"]}
    fix = next(r for r in out["recommendations"] if r["entity"]["type"] == "campaign")
    assert fix["entity"]["name"] == "PMax All" and fix["impact"]["amount"] == 300
    # Without a target, more budget is only a suggestion relative to the average.
    assert recs["raise_budgets"]["severity"] == "info"
    assert recs["raise_budgets"]["basis"] == "account_average"


async def test_questions_follow_connected_sources_and_priority(client, ws):  # noqa: F811
    out, _ = await _insights(client, ws)
    qs = {q["id"]: q for q in out["questions"]}
    assert len(qs) == len(insights.QUESTIONS) == 32
    # Google Ads only: Shopify, Meta, SEO and profit questions are unavailable.
    for qid in ("sales_last_month", "profit", "google_vs_meta", "organic_traffic"):
        assert qs[qid]["status"] == "unavailable" and qs[qid]["answer"] is None
    assert qs["google_vs_meta"]["missing"] == ["meta_ads"]
    assert qs["profit"]["note"] == "Needs Shopify and Product costs."
    assert qs["gads_spend_last_month"]["status"] == "answered"
    assert "$450" in qs["gads_spend_last_month"]["answer"]
    # CAC needs real customers: cost per Google-reported conversion is not CAC.
    assert qs["cac"]["status"] == "unavailable" and qs["cac"]["hint"].startswith("Connect Shopify")
    assert qs["wasting_campaigns"]["priority"] == "critical"
    assert qs["top_conversion_campaigns"]["answer"].startswith("“Brand Search”")
    assert qs["mobile_sales"]["status"] == "partial"
    # Ordered: answerable first, most urgent first; critical ones lead.
    order = [q["status"] != "unavailable" for q in out["questions"]]
    assert order == sorted(order, reverse=True)
    assert out["questions"][0]["priority"] == "critical"
    ranks = [insights.SEVERITY.index(q["priority"]) for q in out["questions"] if q["answer"]]
    assert ranks == sorted(ranks)

    # Connecting Shopify (simulated, without store figures) lights up Shopify-only
    # questions as needing that integration's data. Answers that don't include store
    # figures stay partial (see test_shopify for the real thing).
    _, inputs = await _insights(client, ws)
    inputs["connected"] = ["google_ads", "shopify"]
    more = {q["id"]: q for q in insights.build(inputs)["questions"]}
    # Shopify isn't read yet, so its questions stay unanswered instead of empty.
    assert more["cac"]["status"] == "unavailable" and more["cac"]["answer"] is None
    assert more["mobile_sales"]["status"] == "partial"
    assert more["profit"]["missing"] == ["product_costs"]


async def test_mixed_currency_and_no_data(client, ws):  # noqa: F811
    out, _ = await _insights(client, ws, accounts=None)
    assert out["status"] == "mixed_currency" and out["questions"] == []
    out, _ = await _insights(client, ws, start=date(2026, 11, 1), end=date(2026, 11, 30))
    assert out["status"] == "no_data" and out["last_activity"] == "2026-09-30"


def test_spend_up_return_down_and_cpa_mode():
    """Pure rules on hand-made inputs: trend alert, and CPA mode without values."""
    t = {
        "cost": {"current": 1200, "change_pct": 40.0},
        "conversions": {"current": 20, "change_pct": -10.0},
        "conversions_value": {"current": 0, "change_pct": None},
        "roas": {"current": None, "change_pct": None},
        "cost_per_conversion": {"current": 60, "change_pct": 55.0},
    }
    camp = lambda i, cost, conv: {  # noqa: E731
        "account": "1",
        "campaign_id": i,
        "campaign": f"C{i}",
        "cost": cost,
        "conversions": conv,
        "conversions_value": 0,
    }
    inp = {
        "currency": "EUR",
        "period": {"start": "2026-09-01", "end": "2026-09-30"},
        "previous_period": {"start": "2026-08-02", "end": "2026-08-31"},
        "totals": t,
        "connected": ["google_ads"],
        "campaigns": [camp(1, 700, 18), camp(2, 500, 2)],
        "campaigns_prev": [camp(1, 600, 15), camp(2, 250, 3)],
    }
    out = insights.build(copy.deepcopy(inp))
    assert not out["headline"]["value_tracking"]
    ids = [a["id"] for a in out["alerts"]]
    assert ids[0] == "spend_up_return_down"
    assert out["metric_flags"]["cost_per_conversion"]["severity"] == "critical"
    # C2: CPA 250 vs 60 account -> wasting; waste = 500 - 2 * 60.
    w = out["campaigns"]["wasting"]
    assert [c["campaign"] for c in w] == ["C2"] and w[0]["wasted"] == 380
    assert any(r["id"] == "investigate_growth" for r in out["recommendations"])
    assert "€" in out["headline"]["summary"]


def test_cli_matches_build():
    inp = {
        "currency": "USD",
        "period": {"start": "2026-09-01", "end": "2026-09-30"},
        "previous_period": {"start": "2026-08-02", "end": "2026-08-31"},
        "totals": None,
        "connected": [],
    }
    res = subprocess.run(
        [sys.executable, "-m", "getmatics.metrics.insights"],
        input=json.dumps(inp),
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(res.stdout) == insights.build(inp)


def test_country_names():
    assert geo.country("2840") == ("US", "United States")
    assert geo.country(2586) == ("PK", "Pakistan")
    assert geo.country("9999999") == (None, "Location 9999999")


# Words that describe store, CRM or accounting data. Google Ads only reports
# conversions and conversion value, so text built from Google Ads data must not use them
# as if they were the same thing (P0-D terminology).
BUSINESS_WORDS = (
    "sale",
    "sold",
    "sell",
    "revenue",
    "profit",
    "customer",
    "order value",
    "cac",
    "pay back",
    "paying back",
)


def _uses_business_words(text: str) -> bool:
    t = text.lower()
    return any(w in t for w in BUSINESS_WORDS)


def test_google_ads_only_questions_use_platform_terms():
    for q in insights.QUESTIONS:
        if q["requires"] == ["google_ads"]:
            assert not _uses_business_words(q["question"]), q["question"]


def test_rule_text_and_dictionary_do_not_equate_conversions_with_sales():
    from getmatics.metrics.dictionary import METRICS

    for line in insights.RULE_TEXT:
        if _uses_business_words(line):
            assert "not" in line.lower(), line
    assert "not" in METRICS["roas"].definition.lower()
    assert "CAC" in METRICS["cost_per_conversion"].definition
    assert "AOV" in METRICS["value_per_conversion"].definition
    for m in METRICS.values():
        assert "sales" not in m.label.lower() and "revenue" not in m.label.lower()


async def test_answers_from_google_ads_use_platform_terms(client, ws):  # noqa: F811
    out, _ = await _insights(client, ws)
    texts = [str(out["headline"]["summary"])]
    for q in out["questions"]:
        if q["answer"]:
            texts.append(q["answer"])
            texts += [str(d.get("label", "")) + " " + str(d.get("value", "")) for d in q["details"]]
    for item in out.get("alerts", []) + out.get("recommendations", []):
        texts += [str(item.get(k, "")) for k in ("title", "detail", "action")]
    for t in texts:
        assert not _uses_business_words(t), t


def test_mcp_instructions_forbid_business_terms():
    from getmatics.mcp_service.main import INSTRUCTIONS

    for term in ('"sales"', '"revenue"', '"CAC"', '"AOV"', '"profit"', "Shopify"):
        assert term in INSTRUCTIONS
