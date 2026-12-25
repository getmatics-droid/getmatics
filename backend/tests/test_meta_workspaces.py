"""Each workspace has its own Meta Ads connection: connecting in one changes nothing in
the others, moves keep history, disconnecting stops one workspace only, and the upgrade
from organization-wide logins keeps every imported row."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest
from alembic.config import Config
from sqlalchemy import func, select, text
from test_api import FakeIdP, sign_in
from test_meta_ads import CLIENT, OWN, FakeMeta, _connect
from test_roles import _join, _mailbox

from alembic import command
from getmatics.app_service.main import create_app
from getmatics.db import get_engine, system_session, tenant_session
from getmatics.integrations.models import AdAccount, Integration, IntegrationCredential
from getmatics.sync import tables as t

pytestmark = pytest.mark.usefixtures("database")


@pytest.fixture
def meta():
    return FakeMeta()


def _client(meta) -> httpx.AsyncClient:
    idp = FakeIdP()
    app = create_app(identity_provider=idp, meta_ads=meta)
    c = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")
    c.idp = idp
    return c


@pytest.fixture
async def client(meta):
    async with _client(meta) as c:
        yield c


async def _org(c, *names: str) -> tuple[str, list[str]]:
    await sign_in(c, c.idp, f"user_{uuid.uuid4().hex}", "owner@example.com")
    org = (await c.post("/api/organizations", json={"name": "Agency"})).json()
    ids = [org["workspaces"][0]["id"]]
    for name in names:
        r = await c.post(f"/api/organizations/{org['id']}/workspaces", json={"name": name})
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    return org["id"], ids


async def _conn(c, ws) -> dict:
    r = await c.get(f"/api/workspaces/{ws}/meta-ads")
    assert r.status_code == 200, r.text
    return r.json()


async def _choose(c, ws, customer_id, move=False) -> httpx.Response:
    account = {"customer_id": str(customer_id), "selected": True, "history_months": 1}
    return await c.put(
        f"/api/workspaces/{ws}/meta-ads/accounts", json={"accounts": [{**account, "move": move}]}
    )


def _by_id(conn) -> dict:
    return {a["customer_id"]: a for a in conn["accounts"]}


async def _row(ws, customer_id) -> AdAccount:
    async with system_session() as s:
        return await s.scalar(
            select(AdAccount).where(
                AdAccount.workspace_id == uuid.UUID(ws), AdAccount.customer_id == customer_id
            )
        )


async def _add_history(s, account_id, ws) -> None:
    await s.execute(
        t.data_coverage.insert().values(
            workspace_id=uuid.UUID(str(ws)),
            ad_account_id=account_id,
            report="campaign_daily",
            first_date=date(2026, 6, 1),
            last_date=date(2026, 12, 1),
            last_synced_at=func.now(),
        )
    )


async def test_connecting_one_workspace_leaves_the_others_alone(client, meta):
    _, (ws1, ws2) = await _org(client, "Two")
    await _connect(client, ws1)
    assert (await _choose(client, ws1, OWN)).status_code == 200

    other = await _conn(client, ws2)
    assert other["status"] == "not_connected"
    assert other["logins"] == [] and other["accounts"] == []
    me = (await client.get("/api/me")).json()
    statuses = {w["id"]: w["google_ads_status"] for w in me["organizations"][0]["workspaces"]}
    assert statuses[ws1] == "connected" and statuses[ws2] != "connected"
    # Nothing to refresh or pick there, and its login cannot be reached from there.
    assert (await client.post(f"/api/workspaces/{ws2}/meta-ads/refresh")).status_code == 404
    assert (await _choose(client, ws2, CLIENT)).status_code == 422
    login1 = (await _conn(client, ws1))["logins"][0]["id"]
    r = await client.delete(f"/api/workspaces/{ws2}/meta-ads/logins/{login1}")
    assert r.status_code == 404

    # The same Facebook user connects the second workspace: a login of its own.
    await _connect(client, ws2)
    second = await _conn(client, ws2)
    assert second["status"] == "connected" and len(second["logins"]) == 1
    assert second["logins"][0]["id"] != login1
    accounts = _by_id(second)
    assert accounts[str(OWN)]["other_selected"] and not accounts[str(OWN)]["selected"]
    assert not accounts[str(CLIENT)]["other_workspace_id"]
    assert (await _choose(client, ws2, CLIENT)).status_code == 200
    assert not _by_id(await _conn(client, ws1))[str(CLIENT)]["selected"]
    assert (await _row(ws1, CLIENT)) is None


async def test_moving_an_account_takes_its_history_to_the_other_login(client, meta):
    _, (ws1, ws2) = await _org(client, "Two")
    await _connect(client, ws1)
    await _connect(client, ws2)
    assert (await _choose(client, ws1, OWN)).status_code == 200
    account = await _row(ws1, OWN)
    async with system_session() as s:
        await _add_history(s, account.id, ws1)

    assert (await _choose(client, ws2, OWN)).status_code == 409
    r = await _choose(client, ws2, OWN, move=True)
    assert r.status_code == 200 and _by_id(r.json())[str(OWN)]["selected"], r.text
    moved = await _row(ws2, OWN)
    assert moved.id == account.id
    assert str(moved.integration_id) == (await _conn(client, ws2))["logins"][0]["id"]
    async with system_session() as s:
        cov = await s.scalar(
            select(t.data_coverage.c.workspace_id).where(
                t.data_coverage.c.ad_account_id == account.id
            )
        )
    assert str(cov) == ws2
    # The first workspace's login still lists it, now as in the other workspace.
    left = _by_id(await _conn(client, ws1))[str(OWN)]
    assert not left["selected"] and left["other_workspace_id"] == ws2
    # Refreshing adds no second row for it.
    await client.post(f"/api/workspaces/{ws1}/meta-ads/refresh")
    assert len((await _conn(client, ws1))["accounts"]) == 2
    # And it can go back.
    assert (await _choose(client, ws1, OWN, move=True)).status_code == 200
    assert (await _row(ws1, OWN)).id == account.id


async def test_disconnecting_keeps_other_connections_working(client, meta):
    _, (ws1, ws2) = await _org(client, "Two")
    async with _client(meta) as stranger:  # another organization, same Facebook user
        _, (ws3,) = await _org(stranger)
        for c, ws in ((client, ws1), (client, ws2), (stranger, ws3)):
            await _connect(c, ws)
        assert (await _choose(client, ws1, OWN)).status_code == 200
        assert (await _choose(client, ws2, CLIENT)).status_code == 200
        # Another organization is never told that an account is imported elsewhere.
        assert not _by_id(await _conn(stranger, ws3))[str(OWN)]["other_workspace_id"]

        login1 = (await _conn(client, ws1))["logins"][0]["id"]
        r = await client.delete(f"/api/workspaces/{ws1}/meta-ads/logins/{login1}")
        assert r.json()["status"] == "disconnected"
        # Meta removes permissions per Facebook user: not while others need them.
        assert meta.revoked == []
        second = await _conn(client, ws2)
        assert second["status"] == "connected" and _by_id(second)[str(CLIENT)]["selected"]

        # A failed attempt (permission unticked) does not break them either.
        granted, meta.scopes = meta.scopes, frozenset({"public_profile"})
        await _connect(client, ws1)
        assert meta.revoked == []
        meta.scopes = granted

        # Meta is asked to remove the permission with the last connection only.
        login2 = second["logins"][0]["id"]
        await client.delete(f"/api/workspaces/{ws2}/meta-ads/logins/{login2}")
        assert meta.revoked == []
        login3 = (await _conn(stranger, ws3))["logins"][0]["id"]
        await stranger.delete(f"/api/workspaces/{ws3}/meta-ads/logins/{login3}")
        assert meta.revoked == ["token-c1"]


async def test_people_of_one_workspace_do_not_see_anothers_login(client, meta):
    _, (ws1, ws2) = await _org(client, "Two")
    _mailbox(client)
    await _connect(client, ws1)
    async with _client(meta) as manager:
        email = f"m{uuid.uuid4().hex[:8]}@example.com"
        user_id = await _join(client, ws2, "manager", email, manager)
        assert (await _conn(manager, ws2))["status"] == "not_connected"
        assert (await manager.get(f"/api/workspaces/{ws1}/meta-ads")).status_code == 404
        async with tenant_session(user_id) as s:
            assert (await s.scalars(select(Integration.id))).all() == []
        # A manager can connect their own workspace.
        r = await _connect(manager, ws2)
        assert r.headers["location"].endswith("meta_ads=connected")
        assert (await _conn(manager, ws2))["status"] == "connected"


# --- upgrade from organization-wide logins --------------------------------------------


async def _alembic(fn, revision: str) -> None:
    await get_engine().dispose()
    cfg = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    await asyncio.to_thread(fn, cfg, revision)


async def _old_login(s, org, user_id, name, status="connected") -> uuid.UUID:
    login = uuid.uuid4()
    await s.execute(
        text(
            "INSERT INTO integrations (id, organization_id, provider, status,"
            " external_user_email, connected_by, connected_at)"
            " VALUES (:i, :o, 'meta_ads', CAST(:s AS integration_status), :n, :u, :at)"
        ),
        {
            "i": login,
            "o": org,
            "s": status,
            "n": name,
            "u": user_id,
            "at": datetime(2026, 12, 22, 9, tzinfo=UTC),
        },
    )
    if status == "connected":
        await s.execute(
            text(
                "INSERT INTO integration_credentials (integration_id, organization_id,"
                " refresh_token_encrypted, scopes) VALUES (:i, :o, 'secret', 'ads_read')"
            ),
            {"i": login, "o": org},
        )
    return login


async def _old_account(s, org, login, customer_id, ws=None, selected=False) -> uuid.UUID:
    account = uuid.uuid4()
    await s.execute(
        text(
            "INSERT INTO ad_accounts (id, organization_id, workspace_id, integration_id,"
            " platform, customer_id, login_customer_id, name, selected)"
            " VALUES (:a, :o, :w, :i, 'meta_ads', :c, :c, 'Shop', :s)"
        ),
        {"a": account, "o": org, "w": ws, "i": login, "c": customer_id, "s": selected},
    )
    return account


async def _connected_from(s, org, ws, user_id) -> None:
    await s.execute(
        text(
            "INSERT INTO audit_events (organization_id, workspace_id, actor_user_id, action,"
            " occurred_at) VALUES (:o, :w, :u, 'meta_ads.connected', '2026-12-22 09:00+00')"
        ),
        {"o": org, "w": ws, "u": user_id},
    )


async def test_upgrade_separates_saved_logins_without_losing_data(client, meta):
    org, (ws1, ws2, ws3, ws4) = await _org(client, "Two", "Three", "Four")
    async with _client(meta) as c2:
        org2, (_, ws6) = await _org(c2, "Six")
        user2 = (await c2.get("/api/me")).json()["id"]
        user = (await client.get("/api/me")).json()["id"]
        await _alembic(command.downgrade, "0016_meta_ads")
        try:
            async with system_session() as s:
                # Connected from 2, imported in 1 and 2; 3 only has old history; 4 nothing.
                await _connected_from(s, org, ws2, user)
                login = await _old_login(s, org, user, "Owner (9)")
                a1 = await _old_account(s, org, login, 11, ws1, True)
                a2 = await _old_account(s, org, login, 22, ws2, True)
                a3 = await _old_account(s, org, login, 33, ws3)
                await _old_account(s, org, login, 44)
                for a, w in ((a1, ws1), (a2, ws2), (a3, ws3)):
                    await _add_history(s, a, w)
                # Another organization: connected from its second workspace, nothing chosen.
                await _connected_from(s, org2, ws6, user2)
                login2 = await _old_login(s, org2, user2, "Owner (9)")
                await _old_account(s, org2, login2, 11)
        finally:
            await _alembic(command.upgrade, "head")

        one, two, three, four = [await _conn(client, w) for w in (ws1, ws2, ws3, ws4)]
        assert [c["status"] for c in (one, two, three, four)] == [
            "connected",
            "connected",
            "disconnected",
            "not_connected",
        ]
        assert two["logins"][0]["id"] == str(login)  # stays where it was connected
        assert one["logins"][0]["id"] != str(login)
        for conn, own in ((one, "11"), (two, "22")):
            assert set(_by_id(conn)) == {"11", "22", "33", "44"}
            assert [a["customer_id"] for a in conn["accounts"] if a["selected"]] == [own]
        assert set(_by_id(three)) == {"33"}
        async with system_session() as s:
            kept = dict(
                (
                    await s.execute(
                        select(
                            t.data_coverage.c.ad_account_id, t.data_coverage.c.workspace_id
                        ).where(t.data_coverage.c.ad_account_id.in_((a1, a2, a3)))
                    )
                ).all()
            )
            assert {a: str(w) for a, w in kept.items()} == {a1: ws1, a2: ws2, a3: ws3}
            tokens = (
                await s.execute(
                    select(Integration.workspace_id, IntegrationCredential.refresh_token_encrypted)
                    .join(IntegrationCredential)
                    .where(Integration.organization_id == uuid.UUID(org))
                )
            ).all()
            assert {(str(w), bytes(tok)) for w, tok in tokens} == {
                (ws1, b"secret"),
                (ws2, b"secret"),
            }
            # Every Meta account in a workspace is reached by that workspace's login.
            strays = await s.scalar(
                select(func.count())
                .select_from(AdAccount)
                .join(Integration, Integration.id == AdAccount.integration_id)
                .where(
                    AdAccount.platform == "meta_ads",
                    AdAccount.workspace_id.is_not(None),
                    AdAccount.workspace_id != Integration.workspace_id,
                )
            )
            assert strays == 0
        assert (await _conn(c2, ws6))["status"] == "connected"

        # Down (logins merge) and up again keeps the imported accounts too.
        await _alembic(command.downgrade, "0016_meta_ads")
        try:
            async with system_session() as s:
                n = await s.scalar(
                    text("SELECT count(*) FROM integrations WHERE organization_id = :o"),
                    {"o": org},
                )
                assert n == 1
        finally:
            await _alembic(command.upgrade, "head")
        assert _by_id(await _conn(client, ws1))["11"]["selected"]
