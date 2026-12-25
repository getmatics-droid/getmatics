"""Sync engine: planning, backfill chaining, idempotent re-fetch, coverage, quota,
errors, monthly history, status API and CSV export, against a fake Google."""

from __future__ import annotations

import csv
import io
import re
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select, text
from test_google_ads import CLIENT_A, FakeGoogle, _connect, _new_workspace

from getmatics.config import get_settings
from getmatics.db import system_session, tenant_session
from getmatics.integrations.google_ads.gateway import GoogleAdsApiError, ReconnectNeeded
from getmatics.seed import SEED
from getmatics.sync import dates, planner
from getmatics.sync import tables as t
from getmatics.sync.worker import Worker

pytestmark = pytest.mark.usefixtures("database")

TZ = "America/New_York"


def _days(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def _metrics(clicks=10):
    return {
        "impressions": "100",
        "clicks": str(clicks),
        "costMicros": "1500000",
        "conversions": 1.5,
        "conversionsValue": 30.0,
        "allConversions": 2.0,
        "allConversionsValue": 40.0,
    }


class FakeAds(FakeGoogle):
    """FakeGoogle plus report data: one campaign, ad group, ad and keyword."""

    def __init__(self):
        super().__init__()
        self.report_queries: list[str] = []
        self.fail_from: dict[str, Exception] = {}

    async def search(self, access_token, customer_id, login_customer_id, query):
        if "FROM customer_client" in query:
            return await super().search(access_token, customer_id, login_customer_id, query)
        self.report_queries.append(query)
        source = re.search(r"FROM (\w+)", query).group(1)
        if source in self.fail_from:
            raise self.fail_from[source]
        base = {"campaign": {"id": "11"}, "adGroup": {"id": "22"}}
        if source == "campaign" and "campaign_budget" in query:
            return [
                {
                    "campaign": {
                        "id": "11",
                        "name": "Brand search",
                        "status": "ENABLED",
                        "advertisingChannelType": "SEARCH",
                    },
                    "campaignBudget": {"amountMicros": "50000000"},
                }
            ]
        if source == "conversion_action":
            return [
                {
                    "conversionAction": {
                        "id": "77",
                        "name": "Contact form",
                        "category": "SUBMIT_LEAD_FORM",
                        "status": "ENABLED",
                        "primaryForGoal": True,
                        "includeInConversionsMetric": True,
                        "countingType": "ONE_PER_CLICK",
                        "attributionModelSettings": {
                            "attributionModel": "GOOGLE_SEARCH_ATTRIBUTION_DATA_DRIVEN"
                        },
                        "clickThroughLookbackWindowDays": "30",
                        "viewThroughLookbackWindowDays": "1",
                    }
                }
            ]
        if source == "ad_group" and "segments.date" not in query:
            return [{**base, "adGroup": {"id": "22", "name": "Shoes", "status": "ENABLED"}}]
        if "segments.month" in query:
            start, end = re.findall(r"'(\d{4}-\d\d-\d\d)'", query)
            months = []
            d = date.fromisoformat(start)
            while d <= date.fromisoformat(end):
                months.append(d)
                d = dates.add_months(d, 1)
            return [
                {**base, "segments": {"month": m.isoformat()}, "metrics": _metrics()}
                for m in months
            ]
        if "segments.date" not in query:
            return []  # other entity reports: nothing in this account
        start, end = (date.fromisoformat(x) for x in re.findall(r"'(\d{4}-\d\d-\d\d)'", query))
        rows = []
        for d in _days(start, end):
            row = {**base, "segments": {"date": d.isoformat()}, "metrics": _metrics()}
            if source == "campaign" and "segments.conversion_action" in query:
                conv = {"conversions": 0.5, "conversionsValue": 10.0}
                prefix = f"customers/{CLIENT_A}"
                for action in ("77", "78"):
                    rows.append(
                        {
                            **base,
                            "segments": {
                                "date": d.isoformat(),
                                "conversionAction": f"{prefix}/conversionActions/{action}",
                            },
                            "metrics": conv,
                        }
                    )
                continue
            if source == "campaign" and "segments.device" in query:
                row["segments"]["device"] = "MOBILE"
            elif source == "campaign" and "segments.hour" in query:
                row["segments"]["hour"] = 9
            elif source == "search_term_view":
                row["searchTermView"] = {"searchTerm": "red shoes"}
                row["segments"]["searchTermMatchType"] = "EXACT"
                rows.append(row)
                rows.append({**row, "metrics": _metrics(clicks=5)})  # same key twice
                continue
            elif source in (
                "geographic_view",
                "shopping_performance_view",
                "asset_group",
                "ad_group_ad",
                "keyword_view",
            ):
                continue  # not used by this account
            rows.append(row)
        return rows


@pytest.fixture
def google():
    return FakeAds()


@pytest.fixture
async def client(google):
    import httpx
    from test_api import FakeIdP

    from getmatics.app_service.main import create_app

    idp = FakeIdP()
    app = create_app(identity_provider=idp, google_ads=google)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as c:
        c.idp = idp
        yield c


async def _drain(google) -> None:
    worker = Worker(google)
    for _ in range(50):
        stats = await worker.run(max_seconds=60)
        if stats.done == 0 and stats.failed == 0 and stats.retried == 0:
            return
    raise AssertionError("queue did not drain")


async def _setup(client, google, history_months=2) -> tuple[str, uuid.UUID]:
    ws_id = await _new_workspace(client)
    await _connect(client, google, ws_id)
    r = await client.put(
        f"/api/workspaces/{ws_id}/google-ads/accounts",
        json={
            "accounts": [
                {"customer_id": str(CLIENT_A), "selected": True, "history_months": history_months}
            ]
        },
    )
    assert r.status_code == 200, r.text
    async with system_session() as s:
        account_id = await s.scalar(
            text("SELECT id FROM ad_accounts WHERE workspace_id = :w AND customer_id = :c"),
            {"w": ws_id, "c": CLIENT_A},
        )
    return ws_id, account_id


async def _count(table, account_id) -> int:
    async with system_session() as s:
        return await s.scalar(
            select(func.count()).select_from(table).where(table.c.ad_account_id == account_id)
        )


def test_date_helpers():
    assert dates.add_months(date(2026, 3, 31), -1) == date(2026, 2, 28)
    assert dates.daily_start(date(2026, 12, 8), 6) == date(2026, 6, 8)
    assert dates.daily_start(date(2026, 12, 8), 48) == date(2023, 11, 9)
    assert dates.monthly_range(date(2026, 12, 8), 37) is None
    assert dates.monthly_range(date(2026, 12, 8), 48) == (date(2022, 12, 1), date(2023, 10, 1))
    assert dates.backfill_chunk(date(2026, 11, 25), date(2025, 1, 1)) == (
        date(2026, 6, 1),
        date(2026, 11, 24),
    )
    assert dates.backfill_chunk(date(2026, 11, 25), date(2026, 6, 8)) == (
        date(2026, 6, 8),
        date(2026, 11, 24),
    )
    assert dates.backfill_chunk(date(2026, 7, 1), date(2026, 6, 8)) == (
        date(2026, 6, 8),
        date(2026, 6, 30),
    )
    assert dates.backfill_chunk(date(2026, 6, 8), date(2026, 6, 8)) is None


async def test_full_import_then_idempotent_refresh(client, google):
    ws_id, account_id = await _setup(client, google, history_months=2)
    await _drain(google)

    today = dates.account_today(TZ)
    start = dates.daily_start(today, 2)
    expected_days = (today - start).days + 1
    assert await _count(t.campaign_daily, account_id) == expected_days
    async with system_session() as s:
        cov = (
            (
                await s.execute(
                    select(t.data_coverage).where(
                        t.data_coverage.c.ad_account_id == account_id,
                        t.data_coverage.c.report == "campaign_daily",
                    )
                )
            )
            .mappings()
            .one()
        )
        name = await s.scalar(
            select(t.campaigns.c.name).where(t.campaigns.c.ad_account_id == account_id)
        )
        st = (
            (
                await s.execute(
                    select(t.search_term_daily)
                    .where(t.search_term_daily.c.ad_account_id == account_id)
                    .limit(1)
                )
            )
            .mappings()
            .one()
        )
    assert (cov["first_date"], cov["last_date"]) == (start, today)
    assert name == "Brand search"
    assert st["clicks"] == 15  # duplicate key rows were summed
    assert await _count(t.campaign_segment_daily, account_id) == 2 * expected_days

    # Re-fetching (late conversions) replaces rows instead of adding to them.
    await planner.plan("weekly", workspace_id=uuid.UUID(ws_id))
    await _drain(google)
    assert await _count(t.campaign_daily, account_id) == expected_days
    async with system_session() as s:
        clicks = await s.scalar(
            select(func.sum(t.campaign_daily.c.clicks)).where(
                t.campaign_daily.c.ad_account_id == account_id
            )
        )
        ops = await s.scalar(select(t.api_usage.c.operations))
    assert clicks == 10 * expected_days and ops > 0

    status = (await client.get(f"/api/workspaces/{ws_id}/sync")).json()
    account = status["accounts"][0]
    assert account["state"] == "up_to_date" and account["progress"] == 100
    assert account["data_from"] == start.isoformat()

    # CSV export with names and money in currency units.
    r = await client.get(
        f"/api/workspaces/{ws_id}/reports/campaign_daily/export",
        params={"start": today.isoformat(), "end": today.isoformat()},
    )
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(r.text.lstrip("﻿"))))
    assert len(rows) == 1
    row = rows[0]
    assert row["campaign"] == "Brand search" and row["account_id"] == "222-000-0002"
    assert row["cost"] == "1.50" and row["ctr"] == "0.1000" and row["roas"] == "20.00"
    r = await client.get(f"/api/workspaces/{ws_id}/reports/campaigns/export")
    assert "Brand search" in r.text
    assert (await client.get(f"/api/workspaces/{ws_id}/reports/nope/export")).status_code == 404


async def test_backfill_goes_newest_first(client, google):
    _, account_id = await _setup(client, google, history_months=3)
    await _drain(google)
    ranges = [
        tuple(re.findall(r"'(\d{4}-\d\d-\d\d)'", q))
        for q in google.report_queries
        if "FROM ad_group\n" in q and "segments.date" in q
    ]
    starts = [r[0] for r in ranges]
    assert starts[1:] == sorted(starts[1:], reverse=True)  # after the recent window
    today = dates.account_today(TZ)
    assert min(starts) == dates.daily_start(today, 3).isoformat()


async def test_monthly_totals_beyond_37_months(client, google):
    _, account_id = await _setup(client, google, history_months=48)
    worker = Worker(google)
    await worker.run(max_seconds=60, max_jobs=40)  # no need to backfill 37 months here
    today = dates.account_today(TZ)
    first, last = dates.monthly_range(today, 48)
    async with system_session() as s:
        months = (
            await s.scalars(
                select(t.campaign_monthly.c.month).where(
                    t.campaign_monthly.c.ad_account_id == account_id
                )
            )
        ).all()
    assert min(months) == first and max(months) == last


async def test_quota_stops_and_requeues(client, google):
    await _setup(client, google)
    worker = Worker(google)
    worker.settings = get_settings().model_copy(update={"google_ads_daily_operation_limit": 1})
    async with system_session() as s:
        await s.execute(
            text(
                "INSERT INTO api_usage (day, provider, operations)"
                " VALUES (CURRENT_DATE, 'google_ads', 5)"
                " ON CONFLICT (day, provider) DO UPDATE SET operations = api_usage.operations + 5"
            )
        )
    stats = await worker.run(max_seconds=30)
    assert stats.stopped_for_quota and stats.done == 0


async def test_reconnect_needed_cancels_queue(client, google):
    ws_id, account_id = await _setup(client, google)
    async with system_session() as s:
        await s.execute(
            text(
                "UPDATE sync_jobs SET status='cancelled'"
                " WHERE ad_account_id <> :a AND status='queued'"
            ),
            {"a": account_id},
        )
    original = google.access_token

    async def dead(token):
        raise ReconnectNeeded("Please reconnect Google Ads.")

    google.access_token = dead
    await Worker(google).run(max_seconds=30)
    google.access_token = original
    conn = (await client.get(f"/api/workspaces/{ws_id}/google-ads")).json()
    assert conn["status"] == "needs_reconnect"
    async with system_session() as s:
        queued = await s.scalar(
            text("SELECT count(*) FROM sync_jobs WHERE ad_account_id = :a AND status='queued'"),
            {"a": account_id},
        )
    assert queued == 0


async def test_bad_report_fails_alone(client, google):
    google.fail_from["keyword_view"] = GoogleAdsApiError(
        "Google Ads API error (HTTP 400: PROHIBITED_SEGMENT_WITH_METRIC_IN_SELECT)",
        ["PROHIBITED_SEGMENT_WITH_METRIC_IN_SELECT"],
        400,
    )
    ws_id, account_id = await _setup(client, google)
    await _drain(google)
    status = (await client.get(f"/api/workspaces/{ws_id}/sync")).json()["accounts"][0]
    assert status["state"] == "attention" and status["failed"] >= 1
    assert any("Keyword performance" in e for e in status["errors"])
    assert await _count(t.campaign_daily, account_id) > 0  # other reports still imported


async def test_other_tenant_cannot_read_synced_data(client, google):
    ws_id, account_id = await _setup(client, google)
    await _drain(google)
    alpha = SEED[0]
    from test_api import sign_in

    await sign_in(client, client.idp, alpha["user"][0], alpha["user"][1])
    assert (await client.get(f"/api/workspaces/{ws_id}/sync")).status_code == 404
    r = await client.get(f"/api/workspaces/{ws_id}/reports/campaign_daily/export")
    assert r.status_code == 404
    async with tenant_session(alpha["user_id"]) as s:
        for table in (t.campaign_daily, t.campaigns, t.sync_jobs, t.data_coverage):
            n = await s.scalar(
                select(func.count())
                .select_from(table)
                .where(table.c.workspace_id == uuid.UUID(ws_id))
            )
            assert n == 0, table.name


async def test_skips_reports_the_account_cannot_have(client, google):
    ws_id, account_id = await _setup(client, google)
    await _drain(google)  # the account only has a Search campaign
    google.report_queries.clear()
    await planner.plan("daily", workspace_id=uuid.UUID(ws_id))
    await _drain(google)
    sources = {re.search(r"FROM (\w+)", q).group(1) for q in google.report_queries}
    assert "asset_group" not in sources and "shopping_performance_view" not in sources
    assert "keyword_view" in sources and "search_term_view" in sources

    # Intraday refresh: one query (campaign performance, last 3 days).
    google.report_queries.clear()
    await planner.plan("intraday", workspace_id=uuid.UUID(ws_id))
    await _drain(google)
    assert len(google.report_queries) == 1 and "FROM campaign" in google.report_queries[0]


async def test_due_modes_ignores_manual_runs(client, google):
    """A manual run is recorded in the schedule but has no interval; it must not
    break planning of the scheduled modes (regression: TypeError on None)."""
    from datetime import UTC, datetime

    from sqlalchemy.dialects.postgresql import insert

    now = datetime.now(UTC)
    async with system_session() as session:
        for mode, at in [("manual", now), ("intraday", now - timedelta(hours=7))]:
            await session.execute(
                insert(t.sync_schedule)
                .values(mode=mode, last_planned_at=at)
                .on_conflict_do_update(index_elements=["mode"], set_={"last_planned_at": at})
            )
    due = await planner.due_modes(now)
    assert "manual" not in due
    assert "intraday" in due


async def test_conversions_by_action_and_settings(client, google):
    """Conversion actions keep their counting and attribution settings, and
    conversions are stored per campaign and action (fractions kept), without the
    clicks or cost Google does not allow with that segment."""
    ws_id, account_id = await _setup(client, google, history_months=1)
    await _drain(google)

    query = next(q for q in google.report_queries if "segments.conversion_action" in q)
    assert "metrics.clicks" not in query and "metrics.cost_micros" not in query

    today = dates.account_today(TZ)
    days = (today - dates.daily_start(today, 1)).days + 1
    assert await _count(t.conversion_action_daily, account_id) == 2 * days
    async with system_session() as s:
        action = (
            (
                await s.execute(
                    select(t.conversion_actions).where(
                        t.conversion_actions.c.ad_account_id == account_id
                    )
                )
            )
            .mappings()
            .one()
        )
        total = await s.scalar(
            select(func.sum(t.conversion_action_daily.c.conversions)).where(
                t.conversion_action_daily.c.ad_account_id == account_id,
                t.conversion_action_daily.c.conversion_action_id == 77,
            )
        )
    assert action["include_in_conversions_metric"] is True
    assert action["counting_type"] == "ONE_PER_CLICK"
    assert action["attribution_model"] == "GOOGLE_SEARCH_ATTRIBUTION_DATA_DRIVEN"
    assert action["click_through_lookback_window_days"] == 30
    assert total == pytest.approx(0.5 * days)

    r = await client.get(
        f"/api/workspaces/{ws_id}/reports/conversion_action_daily/export",
        params={"start": today.isoformat(), "end": today.isoformat()},
    )
    assert r.status_code == 200, r.text
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert {row["conversion_action"] for row in rows} == {"Contact form", ""}
    assert "ctr" not in rows[0] and rows[0]["conversions"] == "0.50"
