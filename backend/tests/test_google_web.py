"""Google Analytics 4 and Search Console: OAuth connect (state, scopes), adding
properties and sites, the refresh / history sync steps, website figures, the MCP
tools and tenant isolation, with a fake Google in place of the real one."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from sqlalchemy import func, select, text
from test_ai_connections import call_tool, connect, mcp_client
from test_api import FakeIdP, sign_in

from getmatics.app_service.main import create_app
from getmatics.config import get_settings
from getmatics.db import system_session
from getmatics.integrations.google_ads.gateway import ReconnectNeeded, TokenGrant
from getmatics.integrations.google_web import models as m
from getmatics.integrations.google_web import sync
from getmatics.integrations.google_web.gateway import (
    ANALYTICS_SCOPE,
    SEARCH_CONSOLE_SCOPE,
    GoogleWebRest,
)
from getmatics.integrations.models import Integration, IntegrationStatus

PROPERTY = "123456789"
SITE = "sc-domain:example.com"


def _days(body_start: str, body_end: str) -> list[date]:
    a, b = date.fromisoformat(body_start), date.fromisoformat(body_end)
    return [a + timedelta(days=i) for i in range((b - a).days + 1)]


class FakeWeb:
    def __init__(self):
        self.codes: dict[str, TokenGrant] = {}
        self.revoked: list[str] = []
        self.reports: list[dict] = []
        self.queries: list[dict] = []
        self.fail_token = False

    def authorization_url(self, state, scope, login_hint=None):
        return f"https://accounts.example/auth?state={state}&scope={scope}"

    def issue(self, scope, email="owner@example.com") -> str:
        code = uuid.uuid4().hex
        self.codes[code] = TokenGrant(
            refresh_token=f"rt-{code}",
            access_token="at",
            scopes=frozenset({"openid", "email", scope}),
            email=email,
        )
        return code

    async def exchange_code(self, code):
        return self.codes[code]

    async def access_token(self, refresh_token):
        if self.fail_token:
            raise ReconnectNeeded("Google no longer accepts this connection.")
        return "at"

    async def revoke(self, token):
        self.revoked.append(token)

    async def ga_properties(self, token):
        return [{"id": PROPERTY, "name": "Shop site", "account_name": "Shop account"}]

    async def ga_property(self, token, property_id):
        return {"name": "Shop site", "currency_code": "USD", "time_zone": "UTC"}

    async def ga_report(self, token, property_id, body):
        self.reports.append(body)
        rng = body["dateRanges"][0]
        dims = [d["name"] for d in body["dimensions"]]
        rows = []
        for d in _days(rng["startDate"], rng["endDate"]):
            base = {"date": d.strftime("%Y%m%d")}
            if dims == ["date"]:
                rows.append(
                    base
                    | {
                        "sessions": "100",
                        "engagedSessions": "60",
                        "newUsers": "40",
                        "keyEvents": "5",
                        "transactions": "2",
                        "purchaseRevenue": "150.5",
                        "totalUsers": "80",
                        "screenPageViews": "300",
                        "userEngagementDuration": "6000",
                    }
                )
            elif "sessionDefaultChannelGroup" in dims:
                for ch, sm, n in (
                    ("Organic Search", "google / organic", "70"),
                    ("Paid Search", "google / cpc", "30"),
                ):
                    rows.append(
                        base
                        | {
                            "sessionDefaultChannelGroup": ch,
                            "sessionSourceMedium": sm,
                            "sessions": n,
                            "engagedSessions": "30",
                            "newUsers": "20",
                            "keyEvents": "2.5",
                            "transactions": "1",
                            "purchaseRevenue": "75.25",
                        }
                    )
            else:
                for page, n in (("/", "80"), ("/products/a", "20")):
                    rows.append(base | {"landingPage": page, "sessions": n, "keyEvents": "1"})
        return rows

    async def gsc_sites(self, token):
        return [{"id": SITE, "permission": "siteOwner"}]

    async def gsc_query(self, token, site_url, body, max_rows):
        self.queries.append(body)
        rows = []
        for d in _days(body["startDate"], body["endDate"]):
            if body["dimensions"] == ["date"]:
                rows.append(
                    {"keys": [d.isoformat()], "clicks": 10, "impressions": 200, "position": 4}
                )
            else:
                for key, clicks in (("blue shoes", 7), ("red shoes", 3)):
                    if body["dimensions"][1] == "page":
                        key = f"https://example.com/{key.replace(' ', '-')}"
                    rows.append(
                        {"keys": [d.isoformat(), key], "clicks": clicks, "impressions": 100,
                         "position": 2.0}
                    )  # fmt: skip
        return rows[:max_rows]


# --- without a database --------------------------------------------------------------


def test_parse_ga_and_gsc():
    data = sync.parse_ga(
        [{"date": "20261201", "sessions": "10", "keyEvents": "1.5", "purchaseRevenue": "9.999"}],
        [{"date": "20261201", "sessionDefaultChannelGroup": "", "sessions": "3"}],
        [{"date": "20261201", "landingPage": "/x", "sessions": "2"}],
    )
    assert data["ga_daily"][0]["day"] == date(2026, 12, 1)
    assert data["ga_daily"][0]["sessions"] == 10
    assert str(data["ga_daily"][0]["key_events"]) == "1.50"
    assert data["ga_channel_daily"][0]["channel"] == "(not set)"
    assert data["ga_page_daily"][0]["page"] == "/x"
    gsc = sync.parse_gsc(
        [{"keys": ["2026-12-01"], "clicks": 1, "impressions": 10, "position": 3.5}],
        [{"keys": ["2026-12-01", "q"], "clicks": 1, "impressions": 4, "position": 2}],
        [],
    )
    assert gsc["gsc_daily"][0]["position_sum"] == 35.0
    assert gsc["gsc_query_daily"][0]["query"] == "q"


async def test_rest_maps_rows_and_pages():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        body = json.loads(request.content)
        if "runReport" in request.url.path:
            rows = [{"dimensionValues": [{"value": "20261201"}], "metricValues": [{"value": "5"}]}]
            return httpx.Response(
                200,
                json={
                    "dimensionHeaders": [{"name": "date"}],
                    "metricHeaders": [{"name": "sessions", "type": "TYPE_INTEGER"}],
                    "rows": rows if body["offset"] == 0 else [],
                    "rowCount": 1,
                },
            )
        assert "sc-domain%3Aexample.com" in request.url.raw_path.decode()
        return httpx.Response(200, json={"rows": [{"keys": ["2026-12-01"], "clicks": 1}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        rest = GoogleWebRest(get_settings(), http)
        rows = await rest.ga_report("at", PROPERTY, {"dimensions": [{"name": "date"}]})
        assert rows == [{"date": "20261201", "sessions": "5"}]
        assert await rest.gsc_query("at", SITE, {"dimensions": ["date"]}, 10) == [
            {"keys": ["2026-12-01"], "clicks": 1}
        ]
    url = rest.authorization_url("nonce", SEARCH_CONSOLE_SCOPE)
    scope = parse_qs(urlparse(url).query)["scope"][0]
    assert scope == f"openid email {SEARCH_CONSOLE_SCOPE}"  # no Google Ads, no Analytics
    assert "/integrations/google/callback" in parse_qs(urlparse(url).query)["redirect_uri"][0]


# --- end to end (needs the database) -----------------------------------------------------


@pytest.fixture
def web():
    return FakeWeb()


@pytest.fixture
async def client(web):
    idp = FakeIdP()
    app = create_app(identity_provider=idp, google_web=web)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as c:
        c.idp = idp
        yield c


async def _new_workspace(client) -> str:
    await sign_in(client, client.idp, f"user_{uuid.uuid4().hex}", "owner@example.com")
    org = (await client.post("/api/organizations", json={"name": "Web"})).json()
    return org["workspaces"][0]["id"]


async def _connect(client, web, ws_id, product, scope=None):
    r = await client.get(
        "/integrations/google/connect", params={"workspace_id": ws_id, "product": product}
    )
    assert r.status_code == 302, r.text
    nonce = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    wanted = ANALYTICS_SCOPE if product == "analytics" else SEARCH_CONSOLE_SCOPE
    code = web.issue(scope or wanted)
    return await client.get("/integrations/google/callback", params={"code": code, "state": nonce})


async def _sync_until_idle(web, now=None) -> list[str]:
    seen = []
    for _ in range(40):
        results = await sync.run_all(web) if now is None else None
        if now is not None:
            results = {str(i): await sync.sync_source(web, i, now) for i in await _ids()}
        seen += list(results.values())
        if all(r == "idle" for r in results.values()):
            return seen
    raise AssertionError(seen)


async def _ids() -> list[uuid.UUID]:
    return await sync.active_source_ids()


@pytest.mark.usefixtures("database")
async def test_connect_add_sync_and_figures(client, web):
    ws = await _new_workspace(client)
    # A refused scope is reported and the token is revoked.
    r = await _connect(client, web, ws, "analytics", scope="openid")
    assert "google_web=analytics%3Ascope" in r.headers["location"]
    assert web.revoked

    for product in ("analytics", "search_console"):
        r = await _connect(client, web, ws, product)
        assert f"google_web={product}%3Aconnected" in r.headers["location"], r.headers

    state = (await client.get(f"/api/workspaces/{ws}/web-sources")).json()
    assert {(x["product"], x["status"]) for x in state["logins"]} == {
        ("analytics", "connected"),
        ("search_console", "connected"),
    }
    logins = {x["product"]: x["id"] for x in state["logins"]}

    avail = (
        await client.get(f"/api/workspaces/{ws}/web-sources/available?product=analytics")
    ).json()
    assert avail[0]["items"][0] == {
        "id": PROPERTY,
        "name": "Shop site",
        "account_name": "Shop account",
        "permission": None,
        "added": False,
    }
    # Only ids the login can read are accepted.
    r = await client.post(
        f"/api/workspaces/{ws}/web-sources",
        json={"product": "analytics", "login_id": logins["analytics"], "external_id": "999"},
    )
    assert r.status_code == 422
    for product, ext in (("analytics", PROPERTY), ("search_console", SITE)):
        r = await client.post(
            f"/api/workspaces/{ws}/web-sources",
            json={
                "product": product,
                "login_id": logins[product],
                "external_id": ext,
                "history_months": 2,
            },
        )
        assert r.status_code == 200, r.text
    sources = r.json()["sources"]
    assert {s["sync_state"] for s in sources} == {"importing_history"}
    assert {s["name"] for s in sources} == {"Shop site", "example.com"}

    results = await _sync_until_idle(web)
    assert any(r.startswith("refreshed") for r in results)
    assert any(r.startswith("history") for r in results)
    # Search Console reads fresh data; every GA request asks for at most 10 metrics.
    assert all(q["dataState"] == "all" and q["type"] == "web" for q in web.queries)
    assert all(len(b["metrics"]) <= 10 for b in web.reports)

    sources = (await client.get(f"/api/workspaces/{ws}/web-sources")).json()["sources"]
    assert {s["sync_state"] for s in sources} == {"up_to_date"}
    today = datetime.now(UTC).date()
    for s in sources:
        assert date.fromisoformat(s["first_day"]) <= today - timedelta(days=58)
        # Search Console's days are Pacific Time.
        assert date.fromisoformat(s["last_day"]) >= today - timedelta(days=1)

    end = today - timedelta(days=1)
    start = end - timedelta(days=9)
    out = (
        await client.get(f"/api/workspaces/{ws}/website", params={"start": start, "end": end})
    ).json()
    prop = out["analytics"]["properties"][0]
    assert prop["totals"]["sessions"] == 1000
    assert prop["totals"]["engagement_rate"] == 0.6
    assert prop["totals"]["revenue"] == 1505.0
    assert prop["totals"]["avg_engagement_seconds_per_session"] == 60.0
    assert prop["previous"]["sessions"] == 1000
    assert [c["name"] for c in prop["channels"]] == ["Organic Search", "Paid Search"]
    assert prop["landing_pages"][0] == prop["landing_pages"][0] | {"name": "/", "sessions": 800}
    assert len(prop["daily"]) == 10
    site = out["search"]["sites"][0]
    assert (
        site["totals"] | {"clicks": 100, "impressions": 2000, "ctr": 0.05, "position": 4.0}
        == (site["totals"])
    )
    assert [q["name"] for q in site["queries"]] == ["blue shoes", "red shoes"]
    assert site["pages"][0]["name"] == "https://example.com/blue-shoes"
    assert any("anonymised" in w for w in out["warnings"])

    # The MCP tools answer from the same figures.
    _, tok = await connect(client, uuid.UUID(ws))
    async with mcp_client() as c:
        period = {"start_date": str(start), "end_date": str(end)}
        traffic = await call_tool(c, tok["access_token"], "get_website_traffic", period)
        searched = await call_tool(
            c, tok["access_token"], "get_search_performance", {"sort_by": "impressions"}
        )
    assert traffic.get("isError") is not True, traffic
    body = traffic["structuredContent"]
    assert body["analytics"]["properties"][0]["totals"]["sessions"] == 1000
    assert "search" not in body
    sc = searched["structuredContent"]
    assert sc["search"]["sites"][0]["site_url"] == SITE
    assert "analytics" not in sc

    # History made longer: imports further back.
    sid = next(s["id"] for s in sources if s["product"] == "analytics")
    r = await client.put(f"/api/workspaces/{ws}/web-sources/{sid}", json={"history_months": 3})
    assert next(s for s in r.json()["sources"] if s["id"] == sid)["history_done"] is False
    await _sync_until_idle(web)
    r = await client.get(f"/api/workspaces/{ws}/web-sources")
    first = next(s for s in r.json()["sources"] if s["id"] == sid)["first_day"]
    assert date.fromisoformat(first) <= today - timedelta(days=88)

    # Remove a source: its data goes with it.
    r = await client.delete(f"/api/workspaces/{ws}/web-sources/{sid}")
    assert [s["product"] for s in r.json()["sources"]] == ["search_console"]
    async with system_session() as s:
        assert await s.scalar(select(func.count()).select_from(m.ga_daily)
                              .where(m.ga_daily.c.source_id == uuid.UUID(sid))) == 0  # fmt: skip


@pytest.mark.usefixtures("database")
async def test_reconnect_disconnect_and_isolation(client, web):
    ws = await _new_workspace(client)
    await _connect(client, web, ws, "search_console")
    state = (await client.get(f"/api/workspaces/{ws}/web-sources")).json()
    login = state["logins"][0]["id"]
    r = await client.post(
        f"/api/workspaces/{ws}/web-sources",
        json={"product": "search_console", "login_id": login, "external_id": SITE},
    )
    sid = uuid.UUID(r.json()["sources"][0]["id"])

    # Another person cannot see the workspace's sources or figures.
    await sign_in(client, client.idp, f"user_{uuid.uuid4().hex}", "other@example.com")
    assert (await client.get(f"/api/workspaces/{ws}/web-sources")).status_code == 404
    assert (await client.get(f"/api/workspaces/{ws}/website")).status_code == 404
    async with system_session() as s:
        owner = await s.scalar(
            text("SELECT connected_by FROM integrations WHERE id = :i"), {"i": login}
        )
        email = await s.scalar(text("SELECT email FROM users WHERE id = :u"), {"u": owner})
        sub = await s.scalar(text("SELECT workos_user_id FROM users WHERE id = :u"), {"u": owner})
    await sign_in(client, client.idp, sub, email)

    # Google refuses the token: the login needs reconnecting, the source says so.
    web.fail_token = True
    assert await sync.sync_source(web, sid) == "reconnect"
    async with system_session() as s:
        integration = await s.get(Integration, uuid.UUID(login))
        assert integration.status == IntegrationStatus.NEEDS_RECONNECT
    src = (await client.get(f"/api/workspaces/{ws}/web-sources")).json()["sources"][0]
    assert src["sync_state"] == "needs_reconnect"

    # Connecting again fixes it and restarts the source.
    web.fail_token = False
    await _connect(client, web, ws, "search_console")
    assert (await sync.sync_source(web, sid)).startswith("refreshed")

    # Disconnect: revoked at Google, nothing more syncs, data stays.
    r = await client.delete(f"/api/workspaces/{ws}/web-sources/logins/{login}")
    assert r.status_code == 200, r.text
    assert r.json()["logins"][0]["status"] == "disconnected"
    assert await sync.sync_source(web, sid) == "not_connected"
    async with system_session() as s:
        assert await s.scalar(select(func.count()).select_from(m.gsc_daily)
                              .where(m.gsc_daily.c.source_id == sid)) > 0  # fmt: skip


@pytest.mark.usefixtures("database")
async def test_mcp_tools_explain_missing_sources(client):
    ws = await _new_workspace(client)
    _, tok = await connect(client, uuid.UUID(ws))
    async with mcp_client() as c:
        a = await call_tool(c, tok["access_token"], "get_website_traffic")
        b = await call_tool(c, tok["access_token"], "get_search_performance")
    assert a["isError"] is True and "Google Analytics 4 property" in a["content"][0]["text"]
    assert b["isError"] is True and "Search Console site" in b["content"][0]["text"]


@pytest.mark.usefixtures("database")
async def test_switched_off_except_for_listed_people(client, web, monkeypatch):
    """Before Google verifies the scopes, only listed people (for the demo video) may
    reach the consent screen; everyone else does not see the feature."""
    ws = await _new_workspace(client)  # signs in as owner@example.com
    settings = get_settings()
    monkeypatch.setattr(settings, "google_web_access", "")
    assert (await client.get(f"/api/workspaces/{ws}/web-sources")).json()["enabled"] is False
    r = await client.get(
        "/integrations/google/connect", params={"workspace_id": ws, "product": "analytics"}
    )
    assert r.status_code == 404
    r = await client.get(f"/api/workspaces/{ws}/web-sources/available?product=analytics")
    assert r.status_code == 404
    monkeypatch.setattr(settings, "google_web_access", "someone@example.com, Owner@Example.com")
    assert (await client.get(f"/api/workspaces/{ws}/web-sources")).json()["enabled"] is True
    r = await _connect(client, web, ws, "analytics")
    assert "analytics%3Aconnected" in r.headers["location"]
