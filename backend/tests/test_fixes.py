"""Fix this week: what makes the list and in which order, no spend listed twice, done
and dismissed, whether a fix worked, and the API on hand-made reports."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select, update
from test_api import sign_in
from test_insights_v2 import _camp, _inp, _t
from test_metrics import client  # noqa: F401

from getmatics import audit
from getmatics.db import system_session
from getmatics.integrations.models import AdAccount, Integration, IntegrationStatus
from getmatics.metrics import fixes
from getmatics.sync import tables as t

ACC = "111-000-0011"
TODAY = date(2026, 10, 1)


def _inputs(**kw):
    """$2,800 spent, 80 conversions ($35 each): one dead campaign, one weak one."""
    camps = [
        _camp(1, 1500, 60, 9000, clicks=900, search_budget_lost_impression_share=0.3),
        _camp(2, 700, 18, 2000),
        _camp(3, 300, 0, 0, clicks=220, channel="DISPLAY"),
        _camp(4, 300, 2, 200),
    ]
    totals = _t(cost=2800, conversions=80, conversions_value=11200, clicks=1600)
    return _inp(totals, camps, today=TODAY.isoformat(), **kw)


def _term(name, cost, campaign=1, groups=(11,), clicks=40):
    return {
        "account": ACC,
        "campaign_id": campaign,
        "search_term": name,
        "ad_group_ids": list(groups),
        "cost": cost,
        "clicks": clicks,
    }


def _kw(i, name, cost, group=11, clicks=40):
    return {
        "account": ACC,
        "ad_group_id": group,
        "criterion_id": i,
        "keyword": name,
        "cost": cost,
        "clicks": clicks,
    }


def test_ranked_by_money_and_room_to_grow_last():
    inp = _inputs(
        zero_terms=[_term("cheap tents", 210), _term("too small", 20)],
        zero_products=[
            {
                "account": ACC,
                "product_item_id": "p1",
                "product_title": "Rain poncho",
                "cost": 96.0,
                "clicks": 50,
            }
        ],
    )
    out = fixes.candidates(inp)
    assert [(c["kind"], c["amount"]) for c in out] == [
        ("campaign_zero", 300),
        ("campaign_low", 250),  # $300 for $200 back; at the average 4x that takes $50
        ("search_terms", 210),
        ("products", 96),
        ("raise_budget", None),
    ]
    assert out[2]["title"] == "Block the search “cheap tents”"
    assert out[3]["title"] == "Check price and stock on Rain poncho"
    card = fixes.build(inp, [], {})
    assert len(card["fixes"]) == 3 and card["more"] == 2
    assert not {"entities", "tokens", "bar"} & set(card["fixes"][0])


def test_keyword_and_its_searches_are_one_fix():
    # The searches explain the keyword's spend: block them, don't also pause the keyword.
    inp = _inputs(zero_terms=[_term("a", 90), _term("b", 60)], zero_keywords=[_kw(1, "k", 200)])
    kinds = [c["kind"] for c in fixes.candidates(inp)]
    assert "search_terms" in kinds and "keywords" not in kinds
    # They don't: the keyword is the problem, and pausing it covers the search.
    inp = _inputs(zero_terms=[_term("a", 40)], zero_keywords=[_kw(1, "k", 200)])
    out = [c for c in fixes.candidates(inp) if c["kind"] in ("search_terms", "keywords")]
    assert [c["kind"] for c in out] == ["keywords"]
    # Once paused, its search doesn't come back as a new fix.
    after = fixes.candidates(inp, set(out[0]["tokens"]))
    assert not [c for c in after if c["kind"] in ("search_terms", "keywords")]


def test_blocked_searches_leave_the_group():
    inp = _inputs(zero_terms=[_term("a", 90), _term("b", 60)])
    group = next(c for c in fixes.candidates(inp) if c["kind"] == "search_terms")
    assert group["title"] == "Block 2 searches that don't convert" and group["amount"] == 150
    rest = fixes.candidates(inp, {group["tokens"][0]})
    left = next(c for c in rest if c["kind"] == "search_terms")
    assert left["title"] == "Block the search “b”" and left["key"] != group["key"]


def test_no_conversions_anywhere_only_asks_for_tracking():
    inp = _inp(
        _t(cost=500, conversions=0, conversions_value=0, clicks=300),
        [_camp(1, 500, 0, 0)],
        account_daily=[{"account": ACC, "date": "2026-09-30", "cost": 500.0, "conversions": 0.0}],
    )
    out = fixes.candidates(inp)
    assert [(c["kind"], c["amount"]) for c in out] == [("tracking", 500)]


def test_conversions_that_stop_are_a_tracking_fix():
    days = [
        {
            "account": ACC,
            "date": f"2026-09-{d:02d}",
            "cost": 100.0,
            "conversions": 3.0 if d <= 27 else 0.0,
        }
        for d in range(1, 31)
    ]
    out = fixes.candidates(_inputs(account_daily=days, zero_terms=[_term("a", 90)]))
    tracking = next(c for c in out if c["kind"] == "tracking")
    assert tracking["amount"] == 300 and tracking["bar"]["daily_conversions"] == 3
    # Clicks without conversions prove nothing while tracking may be broken.
    assert not [c for c in out if c["kind"] == "search_terms"]


def _x(days, cost, conversions=0.0, value=0.0):
    return {"days": days, "cost": cost, "conversions": conversions, "value": value}


def _judge(kind, days_since, before, after, **bar):
    snap = {"kind": kind, "currency": "USD", "bar": bar}
    acted = date(2026, 10, 1)
    return fixes.judge(snap, acted, acted + timedelta(days=days_since + 1), before, after)


@pytest.mark.parametrize(
    ("kind", "after", "bar", "state"),
    [
        ("search_terms", _x(7, 0), {}, "worked"),
        ("search_terms", _x(7, 25), {}, "partly"),
        ("search_terms", _x(7, 70), {}, "not_yet"),
        ("search_terms", _x(6, 0), {}, "checking"),
        ("campaign_zero", _x(7, 70), {}, "checking"),  # conversions may still arrive
        ("campaign_zero", _x(21, 210), {}, "not_yet"),
        ("campaign_zero", _x(14, 140, 4), {"cost_per_conversion": 70}, "worked"),
        ("campaign_zero", _x(21, 210, 1), {"cost_per_conversion": 70}, "partly"),
        ("campaign_low", _x(14, 140, 10, 560), {"efficiency": 2, "value": True}, "worked"),
        ("campaign_low", _x(14, 140, 10, 210), {"efficiency": 2, "value": True}, "partly"),
        ("campaign_low", _x(14, 140, 10, 100), {"efficiency": 2, "value": True}, "checking"),
        ("campaign_low", _x(28, 280, 20, 200), {"efficiency": 2, "value": True}, "not_yet"),
        ("campaign_low", _x(28, 280, 2, 900), {"efficiency": 2, "value": True}, "unclear"),
        ("raise_budget", _x(14, 210, 21), {"efficiency": None, "value": False}, "worked"),
        ("raise_budget", _x(14, 141, 14), {"efficiency": None, "value": False}, "not_yet"),
        ("raise_budget", _x(28, 560, 28), {"efficiency": None, "value": False}, "not_yet"),
        ("tracking", _x(3, 30, 9), {"daily_conversions": 3}, "worked"),
        ("tracking", _x(7, 70, 0), {"daily_conversions": 3}, "not_yet"),
        ("tracking", _x(7, 0, 0), {"daily_conversions": 3}, "unclear"),
    ],
)
def test_did_it_work(kind, after, bar, state):
    # Before: $10 a day; efficiency kinds also had 1 conversion and $10 of value a day.
    before = _x(28, 280, 28, 280) if kind in ("campaign_low", "raise_budget") else _x(28, 280)
    out = _judge(kind, after["days"], before, after, **bar)
    assert out["state"] == state, out


def test_result_texts_and_missing_data():
    out = _judge("search_terms", 7, _x(28, 280), _x(7, 7))
    assert out["detail"] == (
        "Spend went from $10.00 to $1.00 a day: $63.00 less over 7 days than at the old rate."
    )
    waiting = _judge("search_terms", 2, _x(28, 280), _x(2, 0))
    assert waiting["check_on"] == "2026-10-09"
    # Ten days later only two are imported: missing days are not zero spend.
    behind = _judge("search_terms", 10, _x(28, 280), _x(2, 0))
    assert behind["state"] == "checking" and "imported" in behind["detail"]
    assert _judge("search_terms", 10, None, None)["state"] == "unavailable"


def _saved(c, status, acted_on):
    snapshot = {k: v for k, v in c.items() if k != "entities"}
    return {"id": uuid.uuid4(), "status": status, "snapshot": snapshot, "acted_on": acted_on}


def test_done_returns_after_28_days_and_dismissed_does_not():
    inp = _inputs()
    first = fixes.candidates(inp)[0]
    ago = lambda n: TODAY - timedelta(days=n)  # noqa: E731
    keys = lambda a: [c["key"] for c in fixes.candidates(inp, fixes.skipped(a, TODAY))]  # noqa: E731
    assert first["key"] not in keys([_saved(first, "done", ago(28))])
    assert first["key"] in keys([_saved(first, "done", ago(29))])
    assert first["key"] not in keys([_saved(first, "dismissed", ago(300))])
    # A tracking break dismissed long ago doesn't hide a new one.
    old = _saved({**first, "kind": "tracking"}, "dismissed", ago(29))
    assert fixes.skipped([old], TODAY) == set()
    assert fixes.build(inp, [old], {})["dismissed"] == []


# --- API ---------------------------------------------------------------------------


@pytest.fixture
async def shop(client):  # noqa: F811
    """42 days to yesterday: C1 converts, C2 spends $20 a day on nothing, and C1's search
    "cheap tents" takes $5 a day without converting."""
    await sign_in(client, client.idp, f"user_{uuid.uuid4().hex}", f"{uuid.uuid4().hex}@example.com")
    org = (await client.post("/api/organizations", json={"name": "Fix shop"})).json()
    ws, org_id = uuid.UUID(org["workspaces"][0]["id"]), uuid.UUID(org["id"])
    integration, account = uuid.uuid4(), uuid.uuid4()
    now = datetime.now(UTC)
    today = now.date()
    owner = {"workspace_id": ws, "ad_account_id": account}

    def row(cost, conv):
        return {
            "impressions": 1000,
            "clicks": 20,
            "cost_micros": cost * 1_000_000,
            "conversions": Decimal(conv),
            "conversions_value": Decimal(conv * 100),
        }

    async with system_session() as s:
        s.add(
            Integration(
                id=integration,
                organization_id=org_id,
                provider="google_ads",
                status=IntegrationStatus.CONNECTED,
            )
        )
        await s.flush()
        s.add(
            AdAccount(
                id=account,
                organization_id=org_id,
                workspace_id=ws,
                integration_id=integration,
                customer_id=5550000055,
                login_customer_id=5550000055,
                name="Fix account",
                currency_code="USD",
                time_zone="UTC",
                selected=True,
                history_months=6,
            )
        )
        await s.flush()
        await s.execute(
            t.campaigns.insert(),
            [
                {**owner, "campaign_id": i, "name": f"C{i}", "status": "ENABLED"}
                | {"channel_type": "SEARCH"}
                for i in (1, 2)
            ],
        )
        days = [today - timedelta(days=n) for n in range(1, 43)]
        await s.execute(
            t.campaign_daily.insert(),
            [{**owner, "date": d, "campaign_id": 1, **row(50, 5)} for d in days]
            + [{**owner, "date": d, "campaign_id": 2, **row(20, 0)} for d in days],
        )
        term = {"ad_group_id": 11, "match_type": "BROAD", "campaign_id": 1}
        await s.execute(
            t.search_term_daily.insert(),
            [{**owner, **term, "date": d, "search_term": "cheap tents", **row(5, 0)} for d in days]
            + [{**owner, **term, "date": d, "search_term": "tents", **row(9, 2)} for d in days]
            # No conversions in this ad group, but the same search converts in another:
            # a campaign negative would block both, so it is not suggested.
            + [
                {**owner, **term, "ad_group_id": g, "date": d, "search_term": "tent", **row(6, c)}
                for d in days
                for g, c in ((11, 0), (12, 1))
            ],
        )
        await s.execute(
            t.data_coverage.insert(),
            [
                {
                    **owner,
                    "report": r,
                    "first_date": days[-1],
                    "last_date": today,
                    "last_synced_at": now,
                }
                for r in ("campaign_daily", "search_term_daily", "keyword_daily", "product_daily")
            ],
        )
    client.ws, client.org, client.account = ws, org, account
    return client


pytestmark_db = pytest.mark.usefixtures("database")


@pytestmark_db
async def test_api_done_measures_dismiss_hides_restore_brings_back(shop):
    url = f"/api/workspaces/{shop.ws}/fixes"
    card = (await shop.get(url)).json()
    assert [(f["title"], f["amount"]) for f in card["fixes"]] == [
        ("Fix or pause “C2”", 560),
        ("Block the search “cheap tents”", 140),
    ]
    assert card["can_edit"] and card["results"] == [] and card["dismissed"] == []
    campaign, term = card["fixes"]

    card = (await shop.post(url, json={"key": term["key"], "action": "done"})).json()
    assert [f["key"] for f in card["fixes"]] == [campaign["key"]]
    assert card["results"][0]["result"]["state"] == "checking"
    again = await shop.post(url, json={"key": term["key"], "action": "done"})
    assert again.status_code == 409  # a double click saves nothing twice

    card = (await shop.post(url, json={"key": campaign["key"], "action": "dismissed"})).json()
    assert card["fixes"] == [] and card["dismissed"][0]["title"] == "Fix or pause “C2”"
    card = (await shop.delete(f"{url}/{card['dismissed'][0]['id']}")).json()
    assert [f["key"] for f in card["fixes"]] == [campaign["key"]]

    # Pretend the search was blocked ten days ago and its spend stopped.
    today = datetime.now(UTC).date()
    acted = today - timedelta(days=10)
    async with system_session() as s:
        snap = await s.scalar(
            select(fixes.workspace_fixes.c.snapshot).where(
                fixes.workspace_fixes.c.workspace_id == shop.ws
            )
        )
        window = {
            "start": (acted - timedelta(days=28)).isoformat(),
            "end": (acted - timedelta(days=1)).isoformat(),
        }
        await s.execute(
            update(fixes.workspace_fixes)
            .where(fixes.workspace_fixes.c.workspace_id == shop.ws)
            .values(acted_on=acted, snapshot={**snap, "window": window})
        )
        await s.execute(
            t.search_term_daily.delete().where(
                t.search_term_daily.c.ad_account_id == shop.account,
                t.search_term_daily.c.search_term == "cheap tents",
                t.search_term_daily.c.date > acted,
            )
        )
    result = (await shop.get(url)).json()["results"][0]["result"]
    assert result["state"] == "worked" and result["days"] == 9
    assert "$5.00 to $0.00 a day: $45.00 less over 9 days" in result["detail"]

    # The report stopped importing right after the fix: no spend is not "worked".
    async with system_session() as s:
        await s.execute(
            update(t.data_coverage)
            .where(
                t.data_coverage.c.ad_account_id == shop.account,
                t.data_coverage.c.report == "search_term_daily",
            )
            .values(last_date=acted + timedelta(days=2))
        )
    result = (await shop.get(url)).json()["results"][0]["result"]
    assert result["state"] == "checking" and "imported" in result["detail"]

    async with system_session() as s:
        actions = set(
            await s.scalars(
                select(audit.audit_events.c.action).where(
                    audit.audit_events.c.workspace_id == shop.ws
                )
            )
        )
    assert {"fix.done", "fix.dismissed", "fix.restored"} <= actions


@pytestmark_db
async def test_api_other_people_and_deleted_data(shop):
    url = f"/api/workspaces/{shop.ws}/fixes"
    key = (await shop.get(url)).json()["fixes"][0]["key"]
    saved = (await shop.post(url, json={"key": key, "action": "done"})).json()["results"][0]
    assert (await shop.post(url, json={"key": key, "action": "maybe"})).status_code == 422
    assert (await shop.delete(f"{url}/{uuid.uuid4()}")).status_code == 404

    # Deleting the account's imported data deletes what its fixes say about it.
    r = await shop.post(
        f"/api/workspaces/{shop.ws}/google-ads/accounts/5550000055/delete-data",
        json={"confirm": "555-000-0055"},
    )
    assert r.status_code == 200, r.text
    async with system_session() as s:
        assert not await s.scalar(
            select(func.count())
            .select_from(fixes.workspace_fixes)
            .where(fixes.workspace_fixes.c.workspace_id == shop.ws)
        )

    await sign_in(shop, shop.idp, f"user_{uuid.uuid4().hex}", f"{uuid.uuid4().hex}@example.com")
    assert (await shop.get(url)).status_code == 404
    assert (await shop.post(url, json={"key": key, "action": "done"})).status_code == 404
    assert (await shop.delete(f"{url}/{saved['id']}")).status_code == 404
