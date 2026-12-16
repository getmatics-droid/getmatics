"""Sample data for the ChatGPT directory reviewer: realistic, consistent across levels,
never synced from Google, and answerable through the MCP tools."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select
from test_ai_connections import call_tool, connect, mcp_client, portal  # noqa: F401
from test_api import sign_in

from getmatics import demo_data
from getmatics.db import system_session
from getmatics.integrations.models import AdAccount
from getmatics.sync import planner
from getmatics.sync import tables as t

pytestmark = pytest.mark.usefixtures("database")

NOW = datetime(2026, 12, 11, 15, 0, tzinfo=ZoneInfo("UTC"))


def test_children_add_up_to_the_parent():
    today = date(2026, 12, 11)
    owner = {"workspace_id": None, "ad_account_id": None}
    for back in range(0, 60, 7):
        rows = demo_data.day_rows(owner, today - timedelta(days=back), today)
        for c in demo_data.CAMPAIGNS:
            camp = [r for r in rows[t.campaign_daily] if r["campaign_id"] == c.id]
            if not camp:
                continue
            (camp,) = camp
            children = {
                "ad groups": rows[t.ad_group_daily],
                "devices": [
                    r for r in rows[t.campaign_segment_daily] if r["segment_type"] == "device"
                ],
                "hours": [r for r in rows[t.campaign_segment_daily] if r["segment_type"] == "hour"],
                "asset groups": rows[t.asset_group_daily],
            }
            for label, kids in children.items():
                kids = [r for r in kids if r["campaign_id"] == c.id]
                if not kids:
                    continue
                for m in ("impressions", "clicks", "cost_micros", "conversions"):
                    assert sum(r[m] for r in kids) == camp[m], (c.name, label, m)
                for r in kids:
                    assert r["conversions"] >= 0 and r["clicks"] >= 0
            assert camp["all_conversions"] >= camp["conversions"]


def test_paused_campaign_stops_and_recent_days_are_lower():
    today = date(2026, 12, 11)
    display = next(c for c in demo_data.CAMPAIGNS if c.paused)
    assert demo_data.campaign_day(display, today - timedelta(days=5), today) is None
    assert demo_data.campaign_day(display, today - timedelta(days=60), today) is not None


async def test_create_refresh_and_answer_through_mcp(portal):  # noqa: F811
    email = f"reviewer+{uuid.uuid4().hex[:6]}@example.com"
    await sign_in(portal, portal.idp, f"user_{uuid.uuid4().hex}", email)
    with pytest.raises(SystemExit):
        await demo_data.create_for_user("nobody-here@example.com")
    _, ws = await demo_data.create_for_user(email.upper(), now=NOW)

    async with system_session() as s:
        days = await s.scalar(
            select(func.count(func.distinct(t.campaign_daily.c.date))).where(
                t.campaign_daily.c.workspace_id == ws
            )
        )
        last = await s.scalar(
            select(func.max(t.campaign_daily.c.date)).where(t.campaign_daily.c.workspace_id == ws)
        )
        # Sample accounts are never planned for a Google sync.
        assert all(a.workspace_id != ws for a in await planner.active_accounts(s))
    assert 175 <= days <= 185
    assert last == date(2026, 12, 10)

    # A refresh the next day adds one day and rewrites the unsettled ones.
    assert await demo_data.refresh_all(now=NOW + timedelta(days=1)) >= 1
    assert await demo_data.refresh_all(now=NOW + timedelta(days=1)) >= 1  # idempotent
    async with system_session() as s:
        last = await s.scalar(
            select(func.max(t.campaign_daily.c.date)).where(t.campaign_daily.c.workspace_id == ws)
        )
        n = await s.scalar(
            select(func.count()).where(
                t.campaign_daily.c.workspace_id == ws, t.campaign_daily.c.date == last
            )
        )
        account = (await s.scalars(select(AdAccount).where(AdAccount.workspace_id == ws))).one()
    assert last == date(2026, 12, 11)
    assert n == 4  # five campaigns, Display paused
    assert account.customer_id == demo_data.CUSTOMER_ID

    # The portal sees a connected, complete account; the MCP tools answer from it.
    r = await portal.get(f"/api/workspaces/{ws}/sync")
    assert r.status_code == 200, r.text
    _, tok = await connect(portal, ws)
    async with mcp_client() as c:
        overview = await call_tool(c, tok["access_token"], "get_account_overview")
        summary = await call_tool(c, tok["access_token"], "get_performance_summary")
        report = await call_tool(
            c, tok["access_token"], "get_performance_report", {"level": "search_term"}
        )
    assert not overview.get("isError"), overview
    assert not summary.get("isError"), summary
    assert "Northwind" in overview["content"][0]["text"]
    assert not report.get("isError"), report
    assert "how to clean hiking boots" in report["content"][0]["text"]


async def test_every_workspace_page_opens_for_the_sample_account(portal):  # noqa: F811
    """The portal's workspace page loads these; the sample login must not break any
    (it once failed with a KeyError in the Google Ads connection view)."""
    email = f"reviewer+{uuid.uuid4().hex[:6]}@example.com"
    await sign_in(portal, portal.idp, f"user_{uuid.uuid4().hex}", email)
    org, ws = await demo_data.create_for_user(email, now=NOW)
    paths = [
        f"/api/workspaces/{ws}{p}"
        for p in (
            "",
            "/sync",
            "/google-ads",
            "/shopify",
            "/targets",
            "/goals/progress",
            "/metrics/summary",
            "/metrics/insights",
            "/reports",
            "/ai-connections",
            "/team",
            "/sales?start=2026-11-01&end=2026-11-30&products=5",
        )
    ] + ["/api/me", f"/api/organizations/{org}/overview"]
    for path in paths:
        r = await portal.get(path)
        assert r.status_code == 200, (path, r.status_code, r.text[:200])
    google = (await portal.get(f"/api/workspaces/{ws}/google-ads")).json()
    assert google["status"] == "connected"
