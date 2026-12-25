"""Access removed at Google or Meta is noticed when a workspace is opened (or by the
sync loop), shown as "reconnect needed", and never mistaken for an outage."""

from __future__ import annotations

import uuid

import httpx
import pytest
from sqlalchemy import select, update
from test_api import FakeIdP, sign_in
from test_google_ads import FakeGoogle, _connect
from test_google_web import FakeWeb
from test_meta_ads import FakeMeta
from test_meta_ads import _connect as _connect_meta
from test_sync import FakeAds

from getmatics.app_service.main import create_app
from getmatics.db import system_session
from getmatics.integrations import crypto, health
from getmatics.integrations.google_ads.gateway import GoogleAdsApiError, GoogleError
from getmatics.integrations.meta_ads.gateway import MetaError, MetaReconnectNeeded
from getmatics.integrations.models import Integration, IntegrationCredential, IntegrationStatus
from getmatics.sync import planner
from getmatics.sync import tables as t
from getmatics.sync.worker import Worker

pytestmark = pytest.mark.usefixtures("database")


class World:
    def __init__(self, google=None):
        self.google, self.web, self.meta = google or FakeGoogle(), FakeWeb(), FakeMeta()
        self.idp = FakeIdP()
        self.app = create_app(
            identity_provider=self.idp,
            google_ads=self.google,
            google_web=self.web,
            meta_ads=self.meta,
        )
        self.gateways = health.Gateways(self.google, self.web, self.meta)

    def client(self) -> httpx.AsyncClient:
        c = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://testserver"
        )
        c.idp = self.idp
        return c

    async def workspace(self, c) -> tuple[uuid.UUID, str]:
        await sign_in(c, self.idp, f"user_{uuid.uuid4().hex}", "owner@example.com")
        org = (await c.post("/api/organizations", json={"name": "Shop"})).json()
        return uuid.UUID(org["id"]), org["workspaces"][0]["id"]

    async def check(self, c, ws) -> bool:
        self.app.state.login_checks.clear()  # as if some time had passed
        r = await c.post(f"/api/workspaces/{ws}/connections/check")
        assert r.status_code == 200, r.text
        return r.json()["changed"]


async def _stored_token(org) -> str:
    async with system_session() as s:
        return crypto.decrypt(
            await s.scalar(
                select(IntegrationCredential.refresh_token_encrypted).where(
                    IntegrationCredential.organization_id == org
                )
            )
        )


async def _status(c, ws, platform="google-ads") -> str:
    return (await c.get(f"/api/workspaces/{ws}/{platform}")).json()["status"]


async def _select(c, ws) -> None:
    body = {"accounts": [{"customer_id": "222-000-0002", "selected": True}]}
    r = await c.put(f"/api/workspaces/{ws}/google-ads/accounts", json=body)
    assert r.status_code == 200, r.text


async def test_removed_google_access_shows_on_opening_the_workspace():
    w = World()
    async with w.client() as c:
        org, ws = await w.workspace(c)
        await _connect(c, w.google, ws)
        await _select(c, ws)
        await planner.plan("manual", uuid.UUID(ws))
        assert not await w.check(c, ws) and await _status(c, ws) == "connected"

        w.google.dead_tokens.add(await _stored_token(org))
        assert await w.check(c, ws)
        assert await _status(c, ws) == "needs_reconnect"
        sync = (await c.get(f"/api/workspaces/{ws}/sync")).json()
        assert sync["summary"]["state"] == "attention"
        async with system_session() as s:
            open_jobs = await s.scalars(
                select(t.sync_jobs.c.id).where(
                    t.sync_jobs.c.workspace_id == uuid.UUID(ws), t.sync_jobs.c.status == "queued"
                )
            )
            assert open_jobs.all() == []

        # Signing in again brings it back.
        await _connect(c, w.google, ws)
        assert not await w.check(c, ws) and await _status(c, ws) == "connected"


async def test_outage_does_not_disconnect(monkeypatch):
    w = World()
    async with w.client() as c:
        _, ws = await w.workspace(c)
        await _connect(c, w.google, ws)
        await _connect_meta(c, ws)

        async def down(_token):
            raise GoogleError("Could not reach Google. Please try again.")

        monkeypatch.setattr(w.google, "access_token", down)
        w.meta.fail = MetaError("Could not reach Meta. Please try again.")
        assert not await w.check(c, ws)
        assert await _status(c, ws) == "connected"
        assert await _status(c, ws, "meta-ads") == "connected"


async def test_removed_meta_and_analytics_access():
    w = World()
    async with w.client() as c:
        org, ws = await w.workspace(c)
        await _connect_meta(c, ws)
        async with system_session() as s:
            login = Integration(
                id=uuid.uuid4(),
                organization_id=org,
                provider="google_analytics",
                status=IntegrationStatus.CONNECTED,
            )
            s.add(login)
            await s.flush()
            s.add(
                IntegrationCredential(
                    integration_id=login.id,
                    organization_id=org,
                    refresh_token_encrypted=crypto.encrypt("rt"),
                    scopes="",
                )
            )
        w.meta.fail = MetaReconnectNeeded("Please reconnect Meta Ads.")
        w.web.fail_token = True
        # The sync loop's check covers every login (here: this organization's).
        found = await health.check_logins(w.gateways, Integration.organization_id == org)
        assert len(found) == 2 and login.id in found
        assert await _status(c, ws, "meta-ads") == "needs_reconnect"


async def test_reconnecting_during_a_check_wins():
    w = World()
    async with w.client() as c:
        org, ws = await w.workspace(c)
        await _connect(c, w.google, ws)
        async with system_session() as s:
            login, old = (
                await s.execute(
                    select(
                        IntegrationCredential.integration_id,
                        IntegrationCredential.refresh_token_encrypted,
                    ).where(IntegrationCredential.organization_id == org)
                )
            ).one()
        await _connect(c, w.google, ws)
        assert not await health._mark(login, old, "removed")
        assert await _status(c, ws) == "connected"


async def test_other_people_cannot_trigger_a_check():
    w = World()
    async with w.client() as c, w.client() as stranger:
        _, ws = await w.workspace(c)
        await w.workspace(stranger)
        r = await stranger.post(f"/api/workspaces/{ws}/connections/check")
        assert r.status_code == 404


async def test_refused_access_token_during_an_import_means_reconnect():
    google = FakeAds()
    w = World(google)
    async with w.client() as c:
        org, ws = await w.workspace(c)
        await _connect(c, google, ws)
        await _select(c, ws)
        async with system_session() as s:  # only this test's jobs
            await s.execute(
                update(t.sync_jobs)
                .where(t.sync_jobs.c.status == "queued")
                .values(status="cancelled")
            )
        await planner.plan("manual", uuid.UUID(ws))
        stored = await _stored_token(org)

        async def refused(*_args):
            google.dead_tokens.add(stored)
            raise GoogleAdsApiError("unauthenticated", ["UNAUTHENTICATED"], 401)

        google.search = refused
        await Worker(google).run(max_jobs=1)
        assert await _status(c, ws) == "needs_reconnect"
