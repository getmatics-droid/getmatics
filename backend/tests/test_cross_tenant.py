"""P0-C negative tests: nobody reaches data outside their own workspaces, through
the REST API, the MCP tools, or the sync worker. Two organizations, and two
workspaces inside one organization with an analyst who belongs to only one."""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import delete, func, insert, select, update
from test_ai_connections import call_tool, connect, mcp_client, rpc
from test_api import FakeIdP, sign_in
from test_metrics import D0, D1, seed_metrics

from getmatics.app_service.main import create_app
from getmatics.db import system_session
from getmatics.integrations.models import AdAccount
from getmatics.oauth.models import OAuthToken
from getmatics.sync import tables as t
from getmatics.tenancy.models import (
    OrganizationMember,
    Role,
    Workspace,
    WorkspaceMember,
    WorkspaceRole,
)

pytestmark = pytest.mark.usefixtures("database")

PERIOD = {"start": str(D0), "end": str(D1), "q": "brand"}


@asynccontextmanager
async def user_client(google=None):
    idp = FakeIdP()
    app = create_app(identity_provider=idp, google_ads=google)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as c:
        c.idp = idp
        yield c


async def _me(c) -> uuid.UUID:
    return uuid.UUID((await c.get("/api/me")).json()["id"])


async def _org_of(ws: uuid.UUID) -> uuid.UUID:
    async with system_session() as s:
        return await s.scalar(select(Workspace.organization_id).where(Workspace.id == ws))


async def _accounts(ws: uuid.UUID) -> list[str]:
    async with system_session() as s:
        ids = (
            await s.scalars(select(AdAccount.customer_id).where(AdAccount.workspace_id == ws))
        ).all()
    return [f"{i:010d}"[:3] + "-" + f"{i:010d}"[3:6] + "-" + f"{i:010d}"[6:] for i in ids]


async def _add_member(org, ws, user_id, role=WorkspaceRole.ANALYST) -> None:
    async with system_session() as s:
        await s.execute(
            insert(OrganizationMember).values(
                organization_id=org, user_id=user_id, role=Role.MEMBER
            )
        )
        await s.execute(insert(WorkspaceMember).values(workspace_id=ws, user_id=user_id, role=role))


TENANT_GETS = [
    "/api/workspaces/{ws}",
    "/api/workspaces/{ws}/metrics/summary",
    "/api/workspaces/{ws}/metrics/trend",
    "/api/workspaces/{ws}/metrics/breakdown/device",
    "/api/workspaces/{ws}/metrics/rank/search_term",
    "/api/workspaces/{ws}/metrics/insights",
    "/api/workspaces/{ws}/metrics/find",
    "/api/workspaces/{ws}/metrics/status",
    "/api/workspaces/{ws}/sync",
    "/api/workspaces/{ws}/reports",
    "/api/workspaces/{ws}/reports/campaign_daily/export",
    "/api/workspaces/{ws}/google-ads",
    "/api/workspaces/{ws}/ai-connections",
    "/api/workspaces/{ws}/targets",
]


async def test_rest_other_organization_sees_nothing():
    async with user_client() as a, user_client() as b:
        ws_a = await seed_metrics(a)
        ws_b = await seed_metrics(b)
        for path in TENANT_GETS:
            r = await b.get(path.format(ws=ws_a), params=PERIOD)
            assert r.status_code in (403, 404), (path, r.status_code, r.text[:200])
            assert "Brand Search" not in r.text and "111-000-0011" not in r.text, path
        # Writes into the other organization's workspace are refused too.
        assert (await b.post(f"/api/workspaces/{ws_a}/sync")).status_code in (403, 404)
        r = await b.put(f"/api/workspaces/{ws_a}/google-ads/accounts", json={"accounts": []})
        assert r.status_code in (403, 404)
        login = (await a.get(f"/api/workspaces/{ws_a}/google-ads")).json()["logins"][0]["id"]
        for ws in (ws_a, ws_b):  # neither through A's workspace nor through B's own
            r = await b.delete(f"/api/workspaces/{ws}/google-ads/logins/{login}")
            assert r.status_code in (403, 404), r.text
        r = await b.post(f"/api/organizations/{await _org_of(ws_a)}/workspaces", json={"name": "x"})
        assert r.status_code in (403, 404)
        # Their own workspace still works, and A's account ids are not found in it.
        assert (
            await b.get(f"/api/workspaces/{ws_b}/metrics/summary", params=PERIOD)
        ).status_code == 200
        async with system_session() as s:
            other = (
                await s.scalars(select(AdAccount.customer_id).where(AdAccount.workspace_id == ws_a))
            ).first()
        # Both seeded workspaces use the same customer ids, so give A's account a unique one.
        async with system_session() as s:
            await s.execute(
                update(AdAccount)
                .where(AdAccount.workspace_id == ws_a, AdAccount.customer_id == other)
                .values(customer_id=9990000099)
            )
        r = await b.get(
            f"/api/workspaces/{ws_b}/metrics/summary",
            params={**PERIOD, "account": "999-000-0099"},
        )
        assert r.status_code == 404


async def test_analyst_limited_to_own_workspace_inside_one_organization():
    async with user_client() as owner, user_client() as analyst:
        ws_data = await seed_metrics(owner)  # the analyst is NOT a member of this one
        org = await _org_of(ws_data)
        r = await owner.post(f"/api/organizations/{org}/workspaces", json={"name": "Client two"})
        assert r.status_code == 201
        ws_two = uuid.UUID(r.json()["id"])
        await sign_in(analyst, analyst.idp, f"user_{uuid.uuid4().hex}", "an@example.com")
        await _add_member(org, ws_two, await _me(analyst))

        me = (await analyst.get("/api/me")).json()
        visible = {w["id"] for o in me["organizations"] for w in o["workspaces"]}
        assert visible == {str(ws_two)}
        for path in TENANT_GETS:
            r = await analyst.get(path.format(ws=ws_data), params=PERIOD)
            assert r.status_code in (403, 404), (path, r.status_code)
        # In their own workspace an analyst may read but not manage.
        assert (await analyst.get(f"/api/workspaces/{ws_two}/sync")).status_code == 200
        assert (await analyst.post(f"/api/workspaces/{ws_two}/sync")).status_code == 403
        hist = {"account": "111-000-0011", "paused": True}
        r = await analyst.post(f"/api/workspaces/{ws_two}/sync/history", json=hist)
        assert r.status_code == 403
        r = await analyst.post(f"/api/workspaces/{ws_data}/sync/history", json=hist)
        assert r.status_code == 404
        r = await analyst.post(f"/api/workspaces/{ws_two}/sync/jobs/{uuid.uuid4()}/retry")
        assert r.status_code == 403
        assert (await analyst.get(f"/api/workspaces/{ws_two}/targets")).status_code == 200
        r = await analyst.put(f"/api/workspaces/{ws_two}/targets", json={"target_roas": 3})
        assert r.status_code == 403
        r = await analyst.put(f"/api/workspaces/{ws_data}/targets", json={"target_roas": 3})
        assert r.status_code == 404
        r = await analyst.post(f"/api/organizations/{org}/workspaces", json={"name": "mine"})
        assert r.status_code == 403


async def test_mcp_token_is_bound_to_one_workspace():
    async with user_client() as a, user_client() as b:
        ws_a = await seed_metrics(a)
        ws_b = await seed_metrics(b)
        async with system_session() as s:
            await s.execute(
                update(AdAccount)
                .where(AdAccount.workspace_id == ws_b)
                .values(customer_id=AdAccount.customer_id + 7)
            )
        _, tok = await connect(a, ws_a)
        b_accounts = await _accounts(ws_b)
        period = {"start_date": str(D0), "end_date": str(D1)}
        async with mcp_client() as c:
            mine = await call_tool(c, tok["access_token"], "get_performance_summary", period)
            theirs = await call_tool(
                c,
                tok["access_token"],
                "get_performance_summary",
                {**period, "accounts": b_accounts[:1]},
            )
            listed = await rpc(c, tok["access_token"], "tools/list")
        assert mine["isError"] is False
        assert theirs["isError"] is True and "Not found" in theirs["content"][0]["text"]
        # No tool takes a workspace argument: the grant decides the workspace.
        for tool in listed.json()["result"]["tools"]:
            assert not any("workspace" in p for p in tool["inputSchema"].get("properties", {}))


async def test_mcp_stops_when_member_is_removed_or_token_expires():
    async with user_client() as owner, user_client() as analyst:
        ws = await seed_metrics(owner)
        await sign_in(analyst, analyst.idp, f"user_{uuid.uuid4().hex}", "an2@example.com")
        analyst_id = await _me(analyst)
        await _add_member(await _org_of(ws), ws, analyst_id)
        _, tok = await connect(analyst, ws)
        period = {"start_date": str(D0), "end_date": str(D1)}
        async with mcp_client() as c:
            ok = await call_tool(c, tok["access_token"], "get_performance_summary", period)
            assert ok["isError"] is False

            async with system_session() as s:
                await s.execute(
                    delete(WorkspaceMember).where(WorkspaceMember.user_id == analyst_id)
                )
                await s.execute(
                    delete(OrganizationMember).where(OrganizationMember.user_id == analyst_id)
                )
            # Losing the workspace role now invalidates the token itself.
            gone = await rpc(
                c,
                tok["access_token"],
                "tools/call",
                {"name": "get_performance_summary", "arguments": period},
            )
            assert gone.status_code == 401
            assert "Brand Search" not in gone.text and "450" not in gone.text

            async with system_session() as s:
                await s.execute(
                    update(OAuthToken)
                    .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
                    .where(OAuthToken.kind == "access")
                )
            r = await rpc(c, tok["access_token"], "tools/list")
            assert r.status_code == 401


async def test_worker_refuses_a_job_whose_account_belongs_to_another_workspace():
    from test_sync import FakeAds, _drain

    google = FakeAds()
    async with user_client() as a, user_client() as b:
        ws_a = await seed_metrics(a)
        ws_b = await seed_metrics(b)
        async with system_session() as s:
            # Jobs other tests left in the queue would be fetched here too.
            await s.execute(delete(t.sync_jobs).where(t.sync_jobs.c.status == "queued"))
            acc_a = (
                await s.scalars(select(AdAccount.id).where(AdAccount.workspace_id == ws_a))
            ).first()
            await s.execute(
                insert(t.sync_jobs).values(
                    id=uuid.uuid4(),
                    workspace_id=ws_b,
                    ad_account_id=acc_a,
                    report="campaign_daily",
                    kind="recent",
                    date_from=D0,
                    date_to=D0,
                )
            )
        await _drain(google)
        async with system_session() as s:
            job = (
                (await s.execute(select(t.sync_jobs).where(t.sync_jobs.c.workspace_id == ws_b)))
                .mappings()
                .one()
            )
            leaked = await s.scalar(
                select(func.count())
                .select_from(t.campaign_daily)
                .where(
                    t.campaign_daily.c.workspace_id == ws_b,
                    t.campaign_daily.c.ad_account_id == acc_a,
                )
            )
        assert job["status"] == "cancelled" and leaked == 0
        assert google.report_queries == []  # nothing was even fetched
