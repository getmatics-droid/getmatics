"""Agency overview and client archiving: one row per client, money never summed
across currencies, missing data shown as missing, archived clients hidden and paused."""

from __future__ import annotations

import uuid

import pytest
from test_api import sign_in
from test_cross_tenant import user_client
from test_goals import _workspace

from getmatics.db import system_session
from getmatics.sync import planner
from getmatics.tenancy.models import Workspace

pytestmark = pytest.mark.usefixtures("database")


async def _org(c, ws: str) -> str:
    return (await c.get(f"/api/workspaces/{ws}")).json()["organization_id"]


async def test_overview_rows_kpis_and_currency_totals():
    async with user_client() as c:
        ws = await _workspace(c)
        org = await _org(c, ws)
        empty = (
            await c.post(f"/api/organizations/{org}/workspaces", json={"name": "New client"})
        ).json()
        r = await c.put(
            f"/api/workspaces/{ws}/targets",
            json={"objective": "sales", "currency": "USD", "target_roas": 2.5},
        )
        assert r.status_code == 200, r.text

        body = (await c.get(f"/api/organizations/{org}/overview")).json()
        assert body["organization"]["can_manage"] is True
        rows = {r["name"]: r for r in body["clients"]}
        shop, new = rows["Goals shop"], rows["New client"]
        assert shop["currency"] == "USD" and shop["spend"] > 0
        assert shop["kpi"]["key"] == "roas"
        assert shop["kpi"]["value"] == pytest.approx(3.0)  # $30 value per $10 spend
        assert shop["kpi"]["target"] == 2.5 and shop["kpi"]["state"] == "on_track"
        assert shop["last_synced_at"] is None or isinstance(shop["last_synced_at"], str)
        # A client with no accounts has no figures, not zeros.
        assert new["id"] == empty["id"]
        assert new["spend"] is None and new["kpi"] is None and new["accounts"] == 0
        assert body["spend_by_currency"] == [
            {"currency": "USD", "spend": pytest.approx(shop["spend"]), "clients": 1}
        ]


async def test_leads_kpi_is_unavailable_until_conversions_are_mapped():
    async with user_client() as c:
        ws = await _workspace(c)
        org = await _org(c, ws)
        await c.put(f"/api/workspaces/{ws}/targets", json={"objective": "leads"})
        row = (await c.get(f"/api/organizations/{org}/overview")).json()["clients"][0]
        assert row["kpi"]["key"] == "cpl"
        assert row["kpi"]["value"] is None and row["kpi"]["reason"]


async def test_other_organizations_cannot_see_the_overview():
    async with user_client() as a, user_client() as b:
        ws = await _workspace(a)
        org = await _org(a, ws)
        await sign_in(b, b.idp, f"user_{uuid.uuid4().hex}", "other@example.com")
        await b.post("/api/organizations", json={"name": "Other"})
        assert (await b.get(f"/api/organizations/{org}/overview")).status_code == 404
        assert (await b.post(f"/api/workspaces/{ws}/archive")).status_code == 404
        assert (await b.get(f"/api/organizations/{org}/archived-workspaces")).status_code == 404


async def test_archive_hides_pauses_sync_and_restore_brings_back():
    async with user_client() as c:
        ws = await _workspace(c)
        org = await _org(c, ws)
        async with system_session() as s:
            assert any(str(a.workspace_id) == ws for a in await planner.active_accounts(s))

        r = await c.post(f"/api/workspaces/{ws}/archive")
        assert r.status_code == 200 and r.json()["archived_at"]
        me = (await c.get("/api/me")).json()
        assert ws not in {w["id"] for o in me["organizations"] for w in o["workspaces"]}
        overview = (await c.get(f"/api/organizations/{org}/overview")).json()
        assert ws not in {r["id"] for r in overview["clients"]}
        archived = (await c.get(f"/api/organizations/{org}/archived-workspaces")).json()
        assert [w["id"] for w in archived] == [ws]
        async with system_session() as s:
            assert not any(str(a.workspace_id) == ws for a in await planner.active_accounts(s))
            # Data is kept.
            assert (await s.get(Workspace, uuid.UUID(ws))) is not None
        events = (await c.get(f"/api/organizations/{org}/audit-events")).json()
        assert "workspace.archived" in {e["action"] for e in events}

        r = await c.post(f"/api/workspaces/{ws}/restore")
        assert r.status_code == 200 and r.json()["archived_at"] is None
        overview = (await c.get(f"/api/organizations/{org}/overview")).json()
        assert ws in {r["id"] for r in overview["clients"]}


async def test_delete_imported_data_needs_confirmation_and_keeps_the_account():
    from sqlalchemy import func, select

    from getmatics.integrations.models import AdAccount
    from getmatics.sync import tables as t

    async with user_client() as c, user_client() as other:
        ws = await _workspace(c)
        org = await _org(c, ws)
        url = f"/api/workspaces/{ws}/google-ads/accounts/777-000-0077/delete-data"
        assert (await c.post(url, json={"confirm": "123"})).status_code == 422

        await sign_in(other, other.idp, f"user_{uuid.uuid4().hex}", "x@example.com")
        await other.post("/api/organizations", json={"name": "Other"})
        assert (await other.post(url, json={"confirm": "7770000077"})).status_code == 404

        r = await c.post(url, json={"confirm": "777-000-0077"})
        assert r.status_code == 200, r.text
        async with system_session() as s:
            acc = await s.scalar(select(AdAccount).where(AdAccount.workspace_id == uuid.UUID(ws)))
            assert acc is not None and acc.selected is False
            left = await s.scalar(
                select(func.count())
                .select_from(t.campaign_daily)
                .where(t.campaign_daily.c.ad_account_id == acc.id)
            )
            assert left == 0
        events = (await c.get(f"/api/organizations/{org}/audit-events")).json()
        assert "google_ads.data_deleted" in {e["action"] for e in events}


async def test_sync_status_reports_last_attempt_and_next_run():
    async with user_client() as c:
        ws = await _workspace(c)
        body = (await c.get(f"/api/workspaces/{ws}/sync")).json()
        assert "next_run_at" in body
        assert "last_attempt_at" in body["accounts"][0]
