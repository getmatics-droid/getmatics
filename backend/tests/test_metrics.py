"""Metrics layer: sums and ratios, impression share, currencies, filters, sorting,
period comparison, trend, breakdowns, data quality and tenant isolation, on
hand-made data with known answers."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from test_api import FakeIdP, sign_in

from getmatics.app_service.main import create_app
from getmatics.db import system_session, tenant_session
from getmatics.integrations.models import AdAccount, Integration, IntegrationStatus
from getmatics.metrics import quality, service
from getmatics.metrics.dictionary import derive
from getmatics.seed import SEED
from getmatics.sync import tables as t

pytestmark = pytest.mark.usefixtures("database")

D0 = date(2026, 9, 1)  # data: Sept 1 to Sept 30 (old enough to be settled)
D1 = date(2026, 9, 30)
USD, EUR = 1110000011, 2220000022


@pytest.fixture
async def client():
    idp = FakeIdP()
    app = create_app(identity_provider=idp)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as c:
        c.idp = idp
        yield c


NO_IS = {
    "search_impression_share": None,
    "search_budget_lost_impression_share": None,
    "search_rank_lost_impression_share": None,
}


def _m(impr, clicks, cost, conv, value):
    return {
        "impressions": impr,
        "clicks": clicks,
        "cost_micros": int(cost * 1_000_000),
        "conversions": Decimal(str(conv)),
        "conversions_value": Decimal(str(value)),
        "all_conversions": Decimal(str(conv)),
        "all_conversions_value": Decimal(str(value)),
    }


@pytest.fixture
async def data(client):
    return await seed_metrics(client)


async def seed_metrics(client) -> uuid.UUID:
    """A workspace with a USD account (2 campaigns) and an EUR account (1 campaign)."""
    await sign_in(client, client.idp, f"user_{uuid.uuid4().hex}", "m@example.com")
    org = (await client.post("/api/organizations", json={"name": "Metrics shop"})).json()
    ws = uuid.UUID(org["workspaces"][0]["id"])
    org_id = uuid.UUID(org["id"])
    integ_id = uuid.uuid4()
    acc = {USD: uuid.uuid4(), EUR: uuid.uuid4()}
    now = datetime.now(UTC)
    async with system_session() as s:
        s.add(
            Integration(
                id=integ_id,
                organization_id=org_id,
                provider="google_ads",
                status=IntegrationStatus.CONNECTED,
            )
        )
        await s.flush()
        for cid, cur in ((USD, "USD"), (EUR, "EUR")):
            s.add(
                AdAccount(
                    id=acc[cid],
                    organization_id=org_id,
                    workspace_id=ws,
                    integration_id=integ_id,
                    customer_id=cid,
                    login_customer_id=cid,
                    name=f"Store {cur}",
                    currency_code=cur,
                    time_zone="UTC",
                    selected=True,
                    history_months=6,
                )
            )
        await s.flush()
        owner = lambda cid: {"workspace_id": ws, "ad_account_id": acc[cid]}  # noqa: E731
        await s.execute(
            t.campaigns.insert(),
            [
                {
                    **owner(USD),
                    "campaign_id": 1,
                    "name": "Brand Search",
                    "status": "ENABLED",
                    "channel_type": "SEARCH",
                    "budget_amount_micros": 20_000_000,
                },
                {
                    **owner(USD),
                    "campaign_id": 2,
                    "name": "PMax All",
                    "status": "ENABLED",
                    "channel_type": "PERFORMANCE_MAX",
                    "budget_amount_micros": None,
                },
                {
                    **owner(EUR),
                    "campaign_id": 3,
                    "name": "EU Search",
                    "status": "PAUSED",
                    "channel_type": "SEARCH",
                    "budget_amount_micros": None,
                },
            ],
        )
        rows = []
        d = D0
        while d <= D1:
            # Campaign 1: day 1 of each week has 1,000 impressions, other days 100.
            big = d.weekday() == 0
            rows.append(
                {
                    **owner(USD),
                    "date": d,
                    "campaign_id": 1,
                    **_m(1000 if big else 100, 10, 5.0, 1, 50),
                    "search_impression_share": Decimal("0.5"),
                    "search_budget_lost_impression_share": Decimal("0.2"),
                    "search_rank_lost_impression_share": Decimal("0.3"),
                }
            )
            rows.append(
                {**owner(USD), "date": d, "campaign_id": 2, **_m(200, 4, 10.0, 0, 0), **NO_IS}
            )
            rows.append(
                {**owner(EUR), "date": d, "campaign_id": 3, **_m(100, 5, 2.0, 1, 10), **NO_IS}
            )
            d += timedelta(days=1)
        await s.execute(t.campaign_daily.insert(), rows)
        await s.execute(
            t.campaign_segment_daily.insert(),
            [
                {
                    **owner(USD),
                    "date": D0,
                    "campaign_id": 1,
                    "segment_type": "device",
                    "segment_value": "MOBILE",
                    **_m(100, 8, 4.0, 1, 50),
                },
                {
                    **owner(USD),
                    "date": D0,
                    "campaign_id": 1,
                    "segment_type": "device",
                    "segment_value": "DESKTOP",
                    **_m(900, 2, 1.0, 0, 0),
                },
            ],
        )
        await s.execute(
            t.campaign_monthly.insert(),
            [
                {**owner(USD), "month": date(2023, 1, 1), "campaign_id": 1, **_m(5, 1, 1.0, 0, 0)},
            ],
        )
        for cid in (USD, EUR):
            for report in ("campaign_daily", "device_daily"):
                await s.execute(
                    t.data_coverage.insert().values(
                        **owner(cid), report=report, first_date=D0, last_date=D1, last_synced_at=now
                    )
                )
    return ws


async def _scope(ws, user_id, start=D0, end=D1, accounts=None):
    async with tenant_session(user_id) as s:
        return await service.resolve(s, ws, start, end, accounts)


async def _user_id(client) -> uuid.UUID:
    return uuid.UUID((await client.get("/api/me")).json()["id"])


def test_derive_uses_sums():
    m = derive(
        {
            "impressions": 1000,
            "clicks": 50,
            "cost_micros": 25_000_000,
            "conversions": Decimal(5),
            "conversions_value": Decimal(100),
        }
    )
    assert m["cost"] == Decimal("25.00") and m["ctr"] == Decimal("0.0500")
    assert m["avg_cpc"] == Decimal("0.50") and m["cpm"] == Decimal("25.00")
    assert m["cost_per_conversion"] == Decimal("5.00") and m["roas"] == Decimal("4.00")
    zero = derive({"impressions": 0, "clicks": 0, "cost_micros": 0})
    assert zero["ctr"] is None and zero["roas"] is None  # no division by zero


async def test_account_summary_and_currencies(client, data):
    uid = await _user_id(client)
    async with tenant_session(uid) as s:
        scope = await service.resolve(s, data, D0, D1)
        out = await service.account_summary(s, scope)
    by = {r["account"]: r for r in out["results"]}
    usd = by["111-000-0011"]
    mondays = sum(1 for i in range(30) if (D0 + timedelta(days=i)).weekday() == 0)
    impressions = mondays * 1000 + (30 - mondays) * 100 + 30 * 200
    assert usd["impressions"] == impressions
    assert usd["clicks"] == 30 * 14 and usd["cost"] == Decimal("450.00")
    assert usd["conversions"] == Decimal("30.00") and usd["roas"] == Decimal("3.33")
    # CTR from sums, not the average of daily CTRs.
    assert usd["ctr"] == (Decimal(420) / Decimal(impressions)).quantize(Decimal("0.0001"))
    assert usd["search_impression_share"] == Decimal("0.5000")
    assert usd["search_budget_lost_impression_share"] == Decimal("0.2000")
    # Two currencies: no grand total, one total per currency, and a warning.
    assert out["totals"] is None and len(out["totals_by_currency"]) == 2
    assert any("different currencies" in w for w in out["warnings"])
    assert out["data_quality"]["status"] == "complete"
    assert out["currency"] is None

    async with tenant_session(uid) as s:
        scope = await service.resolve(s, data, D0, D1, ["222-000-0022"])
        eur = await service.account_summary(s, scope)
    assert eur["currency"] == "EUR" and eur["totals"]["cost"] == Decimal("60.00")


async def test_rank_campaigns_filters_and_sorting(client, data):
    uid = await _user_id(client)
    async with tenant_session(uid) as s:
        scope = await service.resolve(s, data, D0, D1, ["111-000-0011"])
        by_roas = await service.ranked(s, scope, "campaign", sort_by="roas")
        wasting = await service.ranked(
            s, scope, "campaign", service.Filters(zero_conversions=True, min_cost=Decimal(100))
        )
        search = await service.ranked(s, scope, "campaign", service.Filters(channel="search"))
        with pytest.raises(service.BadRequest):
            await service.ranked(s, scope, "campaign", sort_by="nope")
    assert [r["campaign"] for r in by_roas["results"]] == ["Brand Search", "PMax All"]
    assert by_roas["results"][1]["roas"] == Decimal("0.00")
    assert by_roas["results"][0]["daily_budget"] == 20
    assert [r["campaign"] for r in wasting["results"]] == ["PMax All"]
    assert wasting["totals"]["cost"] == Decimal("300.00")
    assert [r["campaign"] for r in search["results"]] == ["Brand Search"]


async def test_compare_trend_breakdown(client, data):
    uid = await _user_id(client)
    async with tenant_session(uid) as s:
        cur = await service.resolve(s, data, date(2026, 9, 16), D1, ["111-000-0011"])
        cmp = await service.compare(s, cur, D0, date(2026, 9, 15))
        weekly = await service.trend(
            s, await service.resolve(s, data, D0, D1, ["111-000-0011"]), "week"
        )
        months = await service.trend(
            s, await service.resolve(s, data, date(2023, 1, 1), D1, ["111-000-0011"]), "month"
        )
        dow = await service.breakdown(s, cur, "day_of_week")
        device = await service.breakdown(
            s, await service.resolve(s, data, D0, D0, ["111-000-0011"]), "device"
        )
    assert cmp["totals"]["cost"]["current"] == Decimal("225.00")
    assert cmp["totals"]["cost"]["change"] == Decimal("0.00")
    assert cmp["totals"]["cost"]["change_pct"] == Decimal("0.0")
    assert sum(r["cost"] for r in weekly["results"]) == Decimal("450.00")
    assert [r["period"] for r in months["results"]][0] == date(2023, 1, 1)
    assert any("monthly totals" in w for w in months["warnings"])
    assert [r["segment"] for r in dow["results"]][0] == "Monday"
    assert [r["segment"] for r in device["results"]] == ["MOBILE", "DESKTOP"]
    assert device["totals"]["clicks"] == 10


async def test_compare_without_earlier_data_or_activity(client, data):
    uid = await _user_id(client)
    async with tenant_session(uid) as s:
        # Earlier period has no data: totals still show, with no previous values.
        cur = await service.resolve(s, data, D0, D1, ["111-000-0011"])
        cmp = await service.compare(s, cur, date(2026, 8, 1), date(2026, 8, 31))
        # A period with no activity at all says where the latest activity is.
        empty = await service.resolve(s, data, date(2026, 11, 1), date(2026, 11, 30), None)
        none = await service.compare(s, empty, date(2026, 10, 1), date(2026, 10, 31))
    assert cmp["totals"]["cost"]["current"] == Decimal("450.00")
    assert cmp["totals"]["cost"]["previous"] is None
    assert cmp["totals"]["cost"]["change_pct"] is None
    assert cmp["last_activity"] is None
    assert none["results"] == [] and none["totals"] is None
    assert none["last_activity"] == D1


async def test_data_quality_tags(client, data):
    uid = await _user_id(client)
    async with tenant_session(uid) as s:
        before = await service.account_summary(
            s, await service.resolve(s, data, date(2026, 8, 20), D1)
        )
        outside = await service.account_summary(
            s, await service.resolve(s, data, date(2026, 1, 1), date(2026, 1, 31))
        )
    assert before["data_quality"]["status"] == "partial"
    assert any("missing (not zero)" in w for w in before["warnings"])
    assert outside["data_quality"]["status"] == "unavailable"
    assert outside["results"] == [] and outside["totals"] is None

    acc = quality.AccountRef(uuid.uuid4(), "1", "x", "USD", "UTC")
    async with system_session() as s:
        q = await quality.assess(s, [acc], "campaign_daily", D0, D1)
    assert q.status == "unavailable"

    async with system_session() as s:
        await s.execute(
            t.data_coverage.update()
            .where(t.data_coverage.c.workspace_id == data)
            .values(last_synced_at=datetime.now(UTC) - timedelta(days=3), last_date=date.today())
        )
    async with tenant_session(uid) as s:
        recent = await service.account_summary(
            s, await service.resolve(s, data, date.today() - timedelta(days=3), date.today())
        )
    statuses = recent["data_quality"]["status"]
    assert statuses == "outdated"
    assert any("Today is not over" in w for w in recent["warnings"])


async def test_find_and_status_and_api(client, data):
    r = await client.get(f"/api/workspaces/{data}/metrics/find", params={"q": "pmax"})
    assert r.status_code == 200
    assert [x["name"] for x in r.json()["results"]] == ["PMax All"]
    r = await client.get(f"/api/workspaces/{data}/metrics/status")
    assert {x["daily_data_from"] for x in r.json()["results"]} == {"2026-09-01"}
    r = await client.get(
        f"/api/workspaces/{data}/metrics/summary",
        params={"start": "2026-09-16", "end": "2026-09-30", "account": "111-000-0011"},
    )
    assert r.status_code == 200 and r.json()["totals"]["cost"]["current"] == 225.0
    r = await client.get(
        f"/api/workspaces/{data}/metrics/rank/campaigns",
        params={"start": "2026-09-01", "end": "2026-09-30", "sort_by": "clicks"},
    )
    assert r.json()["results"][0]["campaign"] == "Brand Search"
    assert (await client.get(f"/api/workspaces/{data}/metrics/rank/nope")).status_code == 404
    r = await client.get(
        f"/api/workspaces/{data}/metrics/summary", params={"account": "999-999-9999"}
    )
    assert r.status_code == 404
    assert len((await client.get("/api/metrics/dictionary")).json()) > 10


async def test_other_tenant_gets_nothing(client, data):
    alpha = SEED[0]
    await sign_in(client, client.idp, alpha["user"][0], alpha["user"][1])
    for path in ("summary", "trend", "status", "rank/campaigns", "breakdown/device"):
        r = await client.get(f"/api/workspaces/{data}/metrics/{path}")
        assert r.status_code == 404, path
    async with tenant_session(alpha["user_id"]) as s:
        with pytest.raises(service.NotFound):
            await service.resolve(s, data, D0, D1)


async def test_redesign_filters_facets_and_split_trend(client, data):
    """Advertising pages: facets over every row, per-campaign series, campaign filters."""
    uid = await _user_id(client)
    async with tenant_session(uid) as s:
        scope = await service.resolve(s, data, D0, D1, ["111-000-0011"])
        ranked = await service.ranked(s, scope, "campaign", limit=1)
        split = await service.trend(s, scope, "week", split_by_campaign=True)
        only_one = await service.compare(s, scope, D0, D1, [2])
        dev = await service.breakdown(s, scope, "device", [2])
        with pytest.raises(service.BadRequest):
            await service.trend(s, scope, "day", level="nope")
    facets = ranked["facets"]
    assert len(ranked["results"]) == 1 and ranked["total_rows"] == 2
    assert facets["converting"] == 1 and facets["non_converting"] == 1
    assert facets["non_converting_cost"] == Decimal("300.00")
    assert {r["campaign_id"] for r in split["results"]} == {1, 2}
    assert sum(r["cost"] for r in split["results"] if r["campaign_id"] == 2) == Decimal("300.00")
    assert only_one["totals"]["cost"]["current"] == Decimal("300.00")
    assert only_one["totals"]["conversions"]["current"] == 0
    assert dev["results"] == []


def test_comparison_period_previous_and_year():
    from getmatics.metrics.routes import comparison_period

    assert comparison_period(date(2026, 10, 1), date(2026, 10, 31), "previous") == (
        date(2026, 8, 31),
        date(2026, 9, 30),
    )
    assert comparison_period(date(2024, 2, 1), date(2024, 2, 29), "year") == (
        date(2023, 2, 1),
        date(2023, 2, 28),
    )


async def test_redesign_api_params(client, data):
    base = f"/api/workspaces/{data}/metrics"
    p = {"start": D0.isoformat(), "end": D1.isoformat(), "account": "111-000-0011"}
    r = await client.get(f"{base}/summary", params={**p, "compare": "year", "campaign_id": 1})
    assert r.status_code == 200
    assert r.json()["previous_period"]["start"] == D0.replace(year=D0.year - 1).isoformat()
    r = await client.get(f"{base}/trend", params={**p, "split": "campaign", "level": "campaign"})
    assert r.status_code == 200 and "campaign_id" in r.json()["results"][0]
    assert (await client.get(f"{base}/trend", params={**p, "level": "x"})).status_code == 422
    assert (await client.get(f"{base}/summary", params={**p, "compare": "x"})).status_code == 422
    r = await client.get(f"{base}/breakdown/device", params={**p, "campaign_id": 1})
    assert r.status_code == 200
