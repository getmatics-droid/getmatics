"""P0-E insights v2: targets, minimum sample, conversion lag, campaign status, bidding
strategy and the full insight record. Pure rules on hand-made figures, plus the targets
API on the seeded workspace from test_metrics."""

from __future__ import annotations

import copy
import uuid
from datetime import date

import pytest
from sqlalchemy import select
from test_insights import _insights
from test_metrics import client, seed_metrics  # noqa: F401

from getmatics import audit
from getmatics.db import system_session
from getmatics.metrics import insights, targets

RECORD_FIELDS = {
    "id",
    "severity",
    "title",
    "explanation",
    "action",
    "evidence",
    "entity",
    "period",
    "impact",
    "source",
    "confidence",
    "basis",
    "target",
    "limitations",
    "link",
}
LOSS_WORDS = ("loss", "losing", "lose money", "cost more than", "bring back", "pay back")


def _t(**cur):
    """Totals block: {metric: {current, change_pct}}; change None unless given."""
    out = {}
    for k, v in cur.items():
        cur_v, ch = v if isinstance(v, tuple) else (v, None)
        out[k] = {"current": cur_v, "change_pct": ch}
    return out


def _camp(
    i, cost, conv, value, clicks=100, status="ENABLED", strategy=None, channel="SEARCH", **kw
):
    return {
        "account": "111-000-0011",
        "campaign_id": i,
        "campaign": f"C{i}",
        "cost": cost,
        "clicks": clicks,
        "conversions": conv,
        "conversions_value": value,
        "status": status,
        "bidding_strategy": strategy,
        "channel": channel,
        **kw,
    }


def _inp(totals, campaigns, **kw):
    return {
        "currency": "USD",
        "period": {"start": "2026-09-01", "end": "2026-09-30"},
        "previous_period": {"start": "2026-08-02", "end": "2026-08-31"},
        "today": "2026-10-20",  # the period is settled: more than 14 days ago
        "totals": totals,
        "connected": ["google_ads"],
        "campaigns": campaigns,
        "campaigns_prev": [],
        **kw,
    }


def _ainsol():
    """The guidelines' example: $1,276.61 spend, $305 value, 11 conversions, 0.24x."""
    totals = _t(cost=1276.61, conversions=11, conversions_value=305, roas=0.2389, clicks=900)
    camps = [
        _camp(
            1,
            900,
            9,
            270,
            clicks=600,
            strategy="MAXIMIZE_CONVERSIONS",
            search_budget_lost_impression_share=0.4,
        ),
        _camp(2, 376.61, 2, 35, clicks=300, strategy="MANUAL_CPC"),
    ]
    return _inp(totals, camps)


def _texts(out):
    for a in out["alerts"] + out["recommendations"]:
        yield from (a["title"], a["explanation"], a["action"] or "")
        yield (a["impact"] or {}).get("text") or ""
    yield out["headline"]["summary"]


def test_ainsol_example_too_little_data_relative_no_budget_no_loss():
    out = insights.build(_ainsol())
    assert out["sample"] == {
        "conversions": 11,
        "minimum": 15,
        "enough": False,
        "note": out["sample"]["note"],
        "lag_days": 0,
    }
    assert "too little data" in out["sample"]["note"]
    assert "too little data" in out["headline"]["summary"]
    assert out["judged_against"] == "account_average"
    # 0.30x is the best in this account, but only relative to its average.
    top = out["campaigns"]["top"]
    assert [c["campaign"] for c in top] == ["C1"]
    assert top[0]["label"] == "Best relative performer" and top[0]["confidence"] == "low"
    assert not top[0]["budget_limited"]
    ids = {r["id"] for r in out["recommendations"]} | {a["id"] for a in out["alerts"]}
    assert "raise_budgets" not in ids and "budget_limited" not in ids
    # ROAS < 1 without a target: a prompt to set one, not a verdict of loss.
    a = next(a for a in out["alerts"] if a["id"] == "set_target")
    assert a["severity"] == "info" and "doesn't show" in a["explanation"]
    for text in _texts(out):
        assert not any(w in text.lower() for w in LOSS_WORDS), text
    assert all(x["severity"] not in ("critical",) for x in out["alerts"] + out["recommendations"])


def test_every_insight_has_the_required_fields():
    inp = _ainsol()
    inp["campaigns"].append(_camp(3, 400, 0, 0, clicks=150))
    inp["totals"] = _t(cost=1676.61, conversions=11, conversions_value=305, clicks=1050)
    out = insights.build(inp)
    items = out["alerts"] + out["recommendations"]
    assert items
    for x in items:
        assert RECORD_FIELDS <= set(x), (x["id"], RECORD_FIELDS - set(x))
        assert x["period"] == {"start": "2026-09-01", "end": "2026-09-30"}
        assert x["source"].startswith("Google Ads")
        assert x["confidence"] in insights.CONFIDENCE
        assert x["basis"] in (
            "target",
            "account_average",
            "previous_period",
            "threshold",
            "observed",
        )
        if x["confidence"] == "low":
            assert x["severity"] != "critical"


def test_targets_change_verdicts_and_allow_budget_advice():
    totals = _t(cost=3000, conversions=60, conversions_value=12000, roas=4.0, clicks=3000)
    camps = [
        _camp(1, 1500, 40, 9000, strategy="TARGET_ROAS", search_budget_lost_impression_share=0.3),
        _camp(2, 1500, 20, 3000, strategy="TARGET_ROAS"),
    ]
    # No target: C1 is 6x vs 4x average -> best relative performer, budget advice is info.
    out = insights.build(_inp(totals, camps))
    recs = {r["id"]: r for r in out["recommendations"]}
    assert recs["raise_budgets"]["severity"] == "info"
    assert "Set a target first" in recs["raise_budgets"]["action"]
    # Target ROAS 5x: C1 meets it (opportunity); C2 at 2x is below target with an estimate.
    tg = targets.for_insights({"target_roas": 5, "currency": "USD"}, "USD")
    out = insights.build(_inp(totals, camps, targets=tg))
    assert out["judged_against"] == "target"
    assert out["target_used"]["value"] == 5
    top = out["campaigns"]["top"]
    assert top[0]["campaign"] == "C1" and top[0]["label"] == "Meets your target"
    recs = {r["id"]: r for r in out["recommendations"]}
    assert recs["raise_budgets"]["severity"] == "opportunity"
    assert recs["raise_budgets"]["target"]["name"] == "target_roas"
    below = next(c for c in out["campaigns"]["wasting"] if c["campaign"] == "C2")
    assert below["issue"] == "below_target" and below["wasted"] == 900  # 1500 - 3000 / 5
    rein = recs["campaign_111-000-0011_2"]
    assert rein["impact"]["kind"] == "estimated_excess" and "estimate" in rein["impact"]["text"]
    assert "target ROAS" in rein["action"]  # follows its Target ROAS bidding
    # Target ROAS 8x: C1 no longer meets it, so no budget advice at all.
    tg = targets.for_insights({"target_roas": 8}, "USD")
    out = insights.build(_inp(totals, camps, targets=tg))
    assert "raise_budgets" not in {r["id"] for r in out["recommendations"]}


def test_target_cpa_only_in_its_currency():
    t = targets.for_insights({"target_cpa": 50, "currency": "EUR", "target_roas": 3}, "USD")
    assert t["target_cpa"] is None and t["currency_mismatch"] and t["target_roas"] == 3
    t = targets.for_insights({"target_cpa": 50, "currency": "USD"}, "USD")
    assert t["target_cpa"] == 50 and not t["currency_mismatch"]
    assert targets.for_insights(None, "USD")["min_conversions"] == 15


def test_paused_campaigns_are_history_not_recommendations():
    totals = _t(cost=1000, conversions=40, conversions_value=4000, roas=4.0, clicks=1000)
    camps = [
        _camp(1, 700, 40, 4000),
        _camp(2, 300, 0, 0, clicks=200, status="PAUSED"),
    ]
    out = insights.build(_inp(totals, camps))
    assert [c["campaign"] for c in out["campaigns"]["history"]] == ["C2"]
    a = next(a for a in out["alerts"] if a["id"] == "spend_without_conversions")
    assert "already paused" in a["explanation"]
    assert not any(r["entity"].get("name") == "C2" for r in out["recommendations"])


def test_no_waste_is_not_called_zero_waste():
    totals = _t(cost=1000, conversions=40, conversions_value=4000, roas=4.0, clicks=1000)
    out = insights.build(_inp(totals, [_camp(1, 500, 20, 2000), _camp(2, 500, 20, 2000)]))
    h = out["headline"]
    assert h["spend_without_conversions"] == 0
    assert "not proof" in h["threshold_note"]
    q = next(q for q in out["questions"] if q["id"] == "wasting_campaigns")
    assert "configured thresholds" in q["answer"] and "not proof" in q["answer"]


def test_conversion_lag_lowers_confidence_of_trends():
    totals = _t(
        cost=(1000, 5.0),
        conversions=(40, -40.0),
        conversions_value=4000,
        roas=4.0,
        clicks=1000,
    )
    camps = [_camp(1, 1000, 40, 4000)]
    settled = insights.build(_inp(copy.deepcopy(totals), camps))
    a = next(a for a in settled["alerts"] if a["id"] == "conversions_down")
    assert a["confidence"] == "high" and not any("late" in x for x in a["limitations"])
    recent = insights.build(_inp(totals, camps, today="2026-10-05"))
    assert recent["sample"]["lag_days"] == 9  # Sep 22..30 are inside the 14-day window
    a = next(a for a in recent["alerts"] if a["id"] == "conversions_down")
    assert a["confidence"] == "medium"
    assert any("late conversions" in x for x in a["limitations"])


def test_bidding_strategy_shapes_segment_advice():
    totals = _t(cost=1000, conversions=40, conversions_value=4000, roas=4.0, clicks=1000)
    devices = [
        {"segment": "MOBILE", "cost": 500, "conversions": 5, "conversions_value": 500, "clicks": 1},
        {
            "segment": "DESKTOP",
            "cost": 500,
            "conversions": 35,
            "conversions_value": 3500,
            "clicks": 1,
        },
    ]
    manual = insights.build(
        _inp(totals, [_camp(1, 1000, 40, 4000, strategy="MANUAL_CPC")], devices=devices)
    )
    smart = insights.build(
        _inp(totals, [_camp(1, 1000, 40, 4000, strategy="TARGET_ROAS")], devices=devices)
    )
    m = next(r for r in manual["recommendations"] if r["id"] == "weak_devices")
    s = next(r for r in smart["recommendations"] if r["id"] == "weak_devices")
    assert "bid adjustment" in m["action"] and "Smart Bidding" not in m["action"]
    assert "ignore device bid adjustments" in s["action"]


def test_new_rules_cpc_ctr_conversion_rate_tracking_sync_budget():
    totals = _t(
        cost=(2000, 30.0),
        clicks=(1000, 5.0),
        impressions=(20000, 0.0),
        avg_cpc=(2.0, 24.0),
        ctr=(0.05, -25.0),
        conversion_rate=(0.04, -30.0),
        conversions=40,
        conversions_value=8000,
        roas=4.0,
    )
    daily = [
        {"date": f"2026-09-{d:02d}", "cost": 60.0, "conversions": 2.0, "clicks": 30.0}
        for d in range(1, 28)
    ]
    daily += [
        {"date": f"2026-09-{d:02d}", "cost": 60.0, "conversions": 0.0, "clicks": 30.0}
        for d in range(28, 31)
    ]
    inp = _inp(
        totals,
        [_camp(1, 2000, 40, 8000)],
        daily=daily,
        sync={"failed_reports": ["search_term_daily"], "connection": "connected"},
        targets=targets.for_insights({"monthly_budget": 1000, "currency": "USD"}, "USD"),
        calendar={
            "month_to_date": {
                "start": "2026-10-01",
                "end": "2026-10-10",
                "previous_start": "2026-09-01",
                "previous_end": "2026-09-10",
                "totals": _t(cost=600),
            }
        },
    )
    out = insights.build(inp)
    ids = {a["id"]: a for a in out["alerts"]}
    assert "price, not volume" in ids["cpc_up"]["explanation"]
    assert "ctr_down" in ids and "conversion_rate_down" in ids
    assert ids["tracking_anomaly"]["title"] == "Conversions stopped suddenly"
    assert ids["sync_failed"]["link"] == {"tab": "data"}
    assert "missing is not zero" in ids["sync_failed"]["explanation"]
    # $600 in 10 days of a 31-day month -> about $1,860 against $1,000.
    assert "$1,860" in ids["budget_pace"]["explanation"]


def test_no_recent_spend_suggests_last_active_period():
    inp = _inp(None, [], last_activity="2026-10-24")
    out = insights.build(inp)
    assert out["status"] == "no_data"
    assert out["suggested_period"] == {"start": "2026-09-25", "end": "2026-10-24"}


def test_account_today_uses_account_time_zone():
    from getmatics.metrics import quality, service

    def scope(tz):
        a = quality.AccountRef(uuid.uuid4(), "1", None, "USD", tz)
        return service.Scope(uuid.uuid4(), "w", [a], date(2026, 1, 1), date(2026, 1, 2))

    # Kiritimati (UTC+14) and Pago Pago (UTC-11) are never on the same date.
    assert insights.account_today(scope("Pacific/Kiritimati")) != insights.account_today(
        scope("Pacific/Pago_Pago")
    )


# --- targets API -----------------------------------------------------------------


@pytest.mark.usefixtures("database")
async def test_targets_api_and_insights_use_them(client):  # noqa: F811
    ws = await seed_metrics(client)
    r = await client.get(f"/api/workspaces/{ws}/targets")
    assert r.status_code == 200
    body = r.json()
    assert body["is_set"] is False and body["min_conversions"] == 15 and body["can_edit"]
    r = await client.put(f"/api/workspaces/{ws}/targets", json={"target_cpa": 10})
    assert r.status_code == 422  # a money target needs its currency
    r = await client.put(
        f"/api/workspaces/{ws}/targets",
        json={"objective": "sales", "target_roas": 5, "currency": "USD", "min_conversions": 10},
    )
    assert r.status_code == 200 and r.json()["is_set"] and float(r.json()["target_roas"]) == 5
    out, _ = await _insights(client, ws)
    assert out["judged_against"] == "target" and out["sample"]["minimum"] == 10
    assert out["campaigns"]["top"][0]["label"] == "Meets your target"
    async with system_session() as s:
        actions = (
            await s.scalars(
                select(audit.audit_events.c.action).where(audit.audit_events.c.workspace_id == ws)
            )
        ).all()
    assert "targets.updated" in actions
