"""P0-C hardening: CSV formula injection, rate limits, unused client cleanup,
and the audit log (who did what, visible only to owners and admins)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError
from test_ai_connections import connect, register
from test_api import FakeIdP, sign_in
from test_cross_tenant import _add_member, _me, _org_of, user_client
from test_metrics import D0, D1, seed_metrics

from getmatics import audit
from getmatics.app_service.main import create_app
from getmatics.db import system_session, tenant_session
from getmatics.oauth import clients
from getmatics.oauth.models import OAuthClient
from getmatics.ratelimit import Limit, RateLimitMiddleware
from getmatics.sync.export import safe_cell, to_csv


def test_csv_cells_that_would_run_as_formulas_become_text():
    rows = [
        {"search_term": '=HYPERLINK("http://x","y")', "clicks": 3, "cost": -1},
        {"search_term": "+cmd", "clicks": 1, "cost": 2},
        {"search_term": "@SUM(A1)", "clicks": 1, "cost": 2},
        {"search_term": "-2+3", "clicks": 1, "cost": 2},
        {"search_term": "red shoes", "clicks": 1, "cost": 2},
    ]
    text = "".join(to_csv(rows, ["x"]))
    assert "'=HYPERLINK" in text and "\n'+cmd" in text and "\n'@SUM" in text
    assert "\n'-2+3" in text and "\nred shoes" in text
    assert ",-1" in text  # numbers are left alone
    assert safe_cell(5) == 5 and safe_cell("\tx") == "'\tx"


async def _ok(scope, receive, send):
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


async def test_rate_limiter_by_ip_and_by_token():
    now = [0.0]
    app = RateLimitMiddleware(
        _ok,
        [Limit("/oauth/register", 2), Limit("/mcp", 1, by="token")],
        clock=lambda: now[0],
    )

    async def hit(path, ip="1.1.1.1", token=None):
        headers = [(b"authorization", b"Bearer " + token.encode())] if token else []
        sent = []

        async def send(m):
            sent.append(m)

        scope = {
            "type": "http",
            "path": path,
            "method": "POST",
            "client": (ip, 1),
            "headers": headers,
        }
        await app(scope, None, send)
        return sent[0]["status"], dict(sent[0]["headers"])

    assert [(await hit("/oauth/register"))[0] for _ in range(3)] == [200, 200, 429]
    status, headers = await hit("/oauth/register")
    assert status == 429 and int(headers[b"retry-after"]) > 0
    assert (await hit("/oauth/register", ip="2.2.2.2"))[0] == 200  # other clients unaffected
    assert (await hit("/mcp", token="a"))[0] == 200
    assert (await hit("/mcp", token="a"))[0] == 429
    assert (await hit("/mcp", token="b"))[0] == 200
    assert (await hit("/other"))[0] == 200  # unlimited paths
    now[0] = 61.0  # next minute
    assert (await hit("/oauth/register"))[0] == 200


@pytest.mark.usefixtures("database")
async def test_open_registration_is_rate_limited_in_the_app():
    app = create_app(identity_provider=FakeIdP())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as c:
        body = {"client_name": "x", "redirect_uris": ["http://localhost:1/cb"]}
        codes = [(await c.post("/oauth/register", json=body)).status_code for _ in range(11)]
    assert codes[:10] == [201] * 10 and codes[10] == 429


@pytest.mark.usefixtures("database")
async def test_unused_registered_clients_are_forgotten_after_a_day():
    async with user_client() as portal:
        ws = await seed_metrics(portal)
        used, _ = await connect(portal, ws)
        unused = await register(portal)
    old = datetime.now(UTC) - timedelta(days=2)
    async with system_session() as s:
        await s.execute(
            update(OAuthClient)
            .where(OAuthClient.client_id.in_([used, unused]))
            .values(created_at=old)
        )
        await clients.forget_unused_clients(s)
        left = set((await s.scalars(select(OAuthClient.client_id))).all())
    assert used in left and unused not in left


@pytest.mark.usefixtures("database")
async def test_audit_log_records_actions_for_owners_only():
    async with user_client() as owner, user_client() as analyst, user_client() as stranger:
        ws = await seed_metrics(owner)
        org = await _org_of(ws)
        owner_id = await _me(owner)
        assert (await owner.post(f"/api/workspaces/{ws}/sync")).status_code in (200, 403, 404)
        r = await owner.get(
            f"/api/workspaces/{ws}/reports/campaign_daily/export",
            params={"start": str(D0), "end": str(D1)},
        )
        assert r.status_code == 200
        _, tok = await connect(owner, ws)
        conn = (await owner.get(f"/api/workspaces/{ws}/ai-connections")).json()["connections"][0]
        assert (await owner.delete(f"/api/ai-connections/{conn['id']}")).status_code == 204

        events = (await owner.get(f"/api/organizations/{org}/audit-events")).json()
        actions = [e["action"] for e in events]
        for a in (
            "organization.created",
            "report.exported",
            "ai_connection.granted",
            "ai_connection.revoked",
        ):
            assert a in actions, actions
        exported = next(e for e in events if e["action"] == "report.exported")
        assert exported["actor_user_id"] == str(owner_id) and exported["target"] == "campaign_daily"
        assert exported["details"]["rows"] > 0
        assert tok["access_token"] not in str(events)  # no secrets in the log

        # An analyst of the organization and a stranger see nothing.
        await sign_in(analyst, analyst.idp, f"user_{uuid.uuid4().hex}", "a@example.com")
        await _add_member(org, ws, await _me(analyst))
        assert (await analyst.get(f"/api/organizations/{org}/audit-events")).json() == []
        await sign_in(stranger, stranger.idp, f"user_{uuid.uuid4().hex}", "s@example.com")
        assert (await stranger.get(f"/api/organizations/{org}/audit-events")).json() == []

        # Nobody can write an event in someone else's name or organization, or edit the log.
        stranger_id = await _me(stranger)
        with pytest.raises(DBAPIError):
            async with tenant_session(stranger_id) as s:
                await audit.record(s, "sync.requested", actor=stranger_id, organization_id=org)
        with pytest.raises(DBAPIError):
            async with tenant_session(owner_id) as s:
                await audit.record(s, "sync.requested", actor=stranger_id, organization_id=org)
        async with tenant_session(owner_id) as s:
            changed = await s.execute(
                update(audit.audit_events)
                .where(audit.audit_events.c.organization_id == org)
                .values(action="x")
            )
            assert changed.rowcount == 0
