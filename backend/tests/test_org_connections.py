"""Organization-level Google logins: one login shared by the organization's
workspaces, one workspace per ad account, moves that keep history, duplicates."""

from __future__ import annotations

import uuid
from datetime import date

import pytest
from sqlalchemy import select, text
from test_api import sign_in
from test_cross_tenant import user_client
from test_google_ads import FakeGoogle, _connect
from test_roles import _join, _mailbox

from getmatics.db import system_session
from getmatics.integrations.models import AdAccount
from getmatics.sync import tables as t

pytestmark = pytest.mark.usefixtures("database")

STORE_A = "222-000-0002"


async def _org_with_two_workspaces(c, google):
    await sign_in(c, c.idp, f"user_{uuid.uuid4().hex}", "owner@example.com")
    org = (
        await c.post("/api/organizations", json={"name": "Agency", "account_type": "agency"})
    ).json()
    ws1 = org["workspaces"][0]["id"]
    r = await c.post(f"/api/organizations/{org['id']}/workspaces", json={"name": "Client two"})
    assert r.status_code == 201, r.text
    ws2 = r.json()["id"]
    r = await _connect(c, google, ws1)
    assert r.headers["location"].endswith("google_ads=connected")
    return org["id"], ws1, ws2


def _accounts(conn) -> dict:
    return {a["customer_id"]: a for a in conn["accounts"]}


async def test_one_login_serves_every_workspace_and_reconnect_reuses_it():
    google = FakeGoogle()
    async with user_client(google) as c:
        _, ws1, ws2 = await _org_with_two_workspaces(c, google)
        conn2 = (await c.get(f"/api/workspaces/{ws2}/google-ads")).json()
        assert conn2["status"] == "connected"  # nothing to connect again
        assert len(conn2["logins"]) == 1 and STORE_A in _accounts(conn2)

        # Connecting the same Google login from the other workspace reconnects it.
        await _connect(c, google, ws2)
        conn2 = (await c.get(f"/api/workspaces/{ws2}/google-ads")).json()
        assert len(conn2["logins"]) == 1
        assert len({a["customer_id"] for a in conn2["accounts"]}) == len(conn2["accounts"])
        me = (await c.get("/api/me")).json()
        statuses = {w["id"]: w["google_ads_status"] for w in me["organizations"][0]["workspaces"]}
        assert statuses[ws1] == statuses[ws2] == "connected"


async def test_an_account_lives_in_one_workspace_and_moves_with_its_history():
    google = FakeGoogle()
    async with user_client(google) as c:
        _, ws1, ws2 = await _org_with_two_workspaces(c, google)
        pick = {"accounts": [{"customer_id": STORE_A, "selected": True}]}
        r = await c.put(f"/api/workspaces/{ws1}/google-ads/accounts", json=pick)
        assert r.status_code == 200 and _accounts(r.json())[STORE_A]["selected"]

        # Some imported history in workspace one.
        async with system_session() as s:
            acc = await s.scalar(
                select(AdAccount).where(
                    AdAccount.workspace_id == uuid.UUID(ws1), AdAccount.selected.is_(True)
                )
            )
            await s.execute(
                t.data_coverage.insert().values(
                    workspace_id=acc.workspace_id,
                    ad_account_id=acc.id,
                    report="campaign_daily",
                    first_date=date(2026, 6, 1),
                    last_date=date(2026, 12, 1),
                    last_synced_at=text("now()"),
                )
            )
            account_id = acc.id

        conn2 = (await c.get(f"/api/workspaces/{ws2}/google-ads")).json()
        a = _accounts(conn2)[STORE_A]
        assert not a["selected"] and a["other_selected"] and a["other_workspace_name"]

        # Picking it in workspace two needs a confirmed move.
        r = await c.put(f"/api/workspaces/{ws2}/google-ads/accounts", json=pick)
        assert r.status_code == 409 and "history moves too" in r.json()["detail"]
        pick["accounts"][0]["move"] = True
        r = await c.put(f"/api/workspaces/{ws2}/google-ads/accounts", json=pick)
        assert r.status_code == 200, r.text
        assert _accounts(r.json())[STORE_A]["selected"]

        async with system_session() as s:
            moved = await s.get(AdAccount, account_id)
            assert str(moved.workspace_id) == ws2 and moved.selected
            cov_ws = await s.scalar(
                select(t.data_coverage.c.workspace_id).where(
                    t.data_coverage.c.ad_account_id == account_id
                )
            )
            assert str(cov_ws) == ws2  # the history came along
        conn1 = (await c.get(f"/api/workspaces/{ws1}/google-ads")).json()
        assert not _accounts(conn1)[STORE_A]["selected"]


async def test_duplicate_from_before_is_resolved_by_keep_here():
    google = FakeGoogle()
    async with user_client(google) as c:
        _, ws1, ws2 = await _org_with_two_workspaces(c, google)
        pick = {"accounts": [{"customer_id": STORE_A, "selected": True}]}
        await c.put(f"/api/workspaces/{ws1}/google-ads/accounts", json=pick)
        # The old model allowed the same account in two workspaces: recreate that.
        async with system_session() as s:
            src = await s.scalar(
                select(AdAccount).where(
                    AdAccount.workspace_id == uuid.UUID(ws1), AdAccount.selected.is_(True)
                )
            )
            s.add(
                AdAccount(
                    id=uuid.uuid4(),
                    organization_id=src.organization_id,
                    workspace_id=uuid.UUID(ws2),
                    integration_id=src.integration_id,
                    customer_id=src.customer_id,
                    login_customer_id=src.login_customer_id,
                    name=src.name,
                    selected=True,
                )
            )
        conn2 = (await c.get(f"/api/workspaces/{ws2}/google-ads")).json()
        assert len(_accounts(conn2)[STORE_A]["also_in"]) == 1
        r = await c.post(f"/api/workspaces/{ws2}/google-ads/accounts/{STORE_A}/keep-here")
        assert r.status_code == 200, r.text
        assert _accounts(r.json())[STORE_A]["also_in"] == []
        conn1 = (await c.get(f"/api/workspaces/{ws1}/google-ads")).json()
        assert not _accounts(conn1)[STORE_A]["selected"]


async def test_workspace_people_see_only_their_accounts_and_cannot_disconnect():
    google = FakeGoogle()
    async with (
        user_client(google) as owner,
        user_client(google) as mgr,
        user_client(google) as viewer,
    ):
        _mailbox(owner)
        _, ws1, ws2 = await _org_with_two_workspaces(owner, google)
        pick = {"accounts": [{"customer_id": STORE_A, "selected": True}]}
        await owner.put(f"/api/workspaces/{ws1}/google-ads/accounts", json=pick)
        login = (await owner.get(f"/api/workspaces/{ws1}/google-ads")).json()["logins"][0]["id"]

        await _join(owner, ws2, "manager", "mgr@example.com", mgr)
        await _join(owner, ws1, "client_viewer", "client@example.com", viewer)

        # A manager of workspace two sees nothing of workspace one's accounts, nor the
        # organization's catalog (only an owner/admin or the login's owner does).
        conn = (await mgr.get(f"/api/workspaces/{ws2}/google-ads")).json()
        assert STORE_A not in _accounts(conn)
        assert conn["logins"] and not conn["logins"][0]["can_manage"]
        r = await mgr.delete(f"/api/workspaces/{ws2}/google-ads/logins/{login}")
        assert r.status_code == 403
        r = await mgr.put(f"/api/workspaces/{ws2}/google-ads/accounts", json=pick)
        assert r.status_code == 422  # unknown to them

        # A client viewer sees their workspace's accounts, not whose login it is.
        conn = (await viewer.get(f"/api/workspaces/{ws1}/google-ads")).json()
        assert set(_accounts(conn)) == {STORE_A}
        assert conn["logins"] == [] and conn["google_email"] is None

        # The owner disconnects: every workspace using the login stops importing.
        r = await owner.delete(f"/api/workspaces/{ws2}/google-ads/logins/{login}")
        assert r.status_code == 200 and r.json()["status"] == "disconnected"
        conn1 = (await owner.get(f"/api/workspaces/{ws1}/google-ads")).json()
        assert not any(a["selected"] for a in conn1["accounts"])
