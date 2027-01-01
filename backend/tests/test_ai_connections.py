"""AI connections end to end: OAuth (registration, CIMD, consent, PKCE, tokens,
refresh, revocation) and the MCP server's tools reading the metrics layer."""

from __future__ import annotations

import base64
import hashlib
import re
import secrets
import uuid
from contextlib import asynccontextmanager
from html import unescape
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from test_api import FakeIdP, sign_in
from test_metrics import D0, D1, seed_metrics

from getmatics.app_service.main import create_app
from getmatics.config import get_settings
from getmatics.mcp_service.main import create_app as create_mcp_app
from getmatics.oauth import clients
from getmatics.tenancy.service import IdentityProfile

pytestmark = pytest.mark.usefixtures("database")

REDIRECT = "http://localhost:6274/oauth/callback"
CHATGPT_ID = "https://chatgpt.com/oauth/client.json"
CHATGPT_REDIRECT = "https://chatgpt.com/connector_platform_oauth_redirect"
ACCEPT = {"Accept": "application/json, text/event-stream"}


@pytest.fixture
async def portal():
    idp = FakeIdP()
    app = create_app(identity_provider=idp)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as c:
        c.idp = idp
        yield c


@asynccontextmanager
async def mcp_client():
    app = create_mcp_app()
    base = get_settings().mcp_base_url
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=base) as c:
            yield c


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )
    return verifier, challenge


async def new_user(portal, name: str = "Shop") -> uuid.UUID:
    await sign_in(portal, portal.idp, f"user_{uuid.uuid4().hex}", "ai@example.com")
    org = (await portal.post("/api/organizations", json={"name": name})).json()
    return uuid.UUID(org["workspaces"][0]["id"])


async def register(portal, redirect: str = REDIRECT) -> str:
    r = await portal.post(
        "/oauth/register", json={"client_name": "MCP Inspector", "redirect_uris": [redirect]}
    )
    assert r.status_code == 201, r.text
    return r.json()["client_id"]


async def authorize(portal, client_id, workspace_id, redirect=REDIRECT, decision="allow"):
    verifier, challenge = pkce()
    state = secrets.token_urlsafe(8)
    r = await portal.get(
        "/oauth/authorize",
        params={
            "client_id": client_id,
            "redirect_uri": redirect,
            "response_type": "code",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "resource": get_settings().mcp_resource,
            "scope": "analytics.read",
        },
    )
    assert r.status_code == 200, r.text
    assert r.headers["x-frame-options"] == "DENY"
    token = unescape(re.search(r'name="request" value="([^"]+)"', r.text).group(1))
    r = await portal.post(
        "/oauth/authorize",
        data={"request": token, "decision": decision, "workspace_id": str(workspace_id)},
    )
    assert r.status_code == 303, r.text
    location = r.headers["location"]
    assert location.startswith(redirect + "?")
    query = {k: v[0] for k, v in parse_qs(urlsplit(location).query).items()}
    assert query["state"] == state
    assert query["iss"] == get_settings().oauth_issuer
    return query, verifier


async def exchange(portal, client_id, code, verifier, redirect=REDIRECT, resource=None):
    return await portal.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": code,
            "redirect_uri": redirect,
            "code_verifier": verifier,
            "resource": resource or get_settings().mcp_resource,
        },
    )


async def connect(portal, workspace_id) -> tuple[str, dict]:
    client_id = await register(portal)
    query, verifier = await authorize(portal, client_id, workspace_id)
    r = await exchange(portal, client_id, query["code"], verifier)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    return client_id, r.json()


async def rpc(c, token, method, params=None, id_=1):
    r = await c.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}},
        headers={**ACCEPT, "Authorization": f"Bearer {token}"},
    )
    return r


async def call_tool(c, token, name, arguments=None):
    r = await rpc(c, token, "tools/call", {"name": name, "arguments": arguments or {}})
    assert r.status_code == 200, r.text
    return r.json()["result"]


# --- metadata ----------------------------------------------------------------------


async def test_authorization_server_metadata(portal):
    meta = (await portal.get("/.well-known/oauth-authorization-server")).json()
    assert meta["issuer"] == "http://testserver"
    assert meta["code_challenge_methods_supported"] == ["S256"]
    assert meta["client_id_metadata_document_supported"] is True
    assert meta["authorization_response_iss_parameter_supported"] is True
    assert meta["token_endpoint_auth_methods_supported"] == ["none"]
    r = await portal.options("/oauth/token", headers={"Origin": "http://localhost:6274"})
    assert r.status_code == 204 and r.headers["access-control-allow-origin"] == "*"


async def test_mcp_requires_token_and_points_to_metadata():
    async with mcp_client() as c:
        r = await rpc(c, "nope", "tools/list")
        assert r.status_code == 401
        assert "resource_metadata=" in r.headers["www-authenticate"]
        for path in (
            "/.well-known/oauth-protected-resource",
            "/.well-known/oauth-protected-resource/mcp",
        ):
            meta = (await c.get(path)).json()
            assert meta["resource"] == get_settings().mcp_resource
            assert meta["authorization_servers"] == ["http://testserver"]


# --- authorization -------------------------------------------------------------------


async def test_authorize_asks_unsigned_user_to_sign_in_and_returns(portal):
    client_id = await register(portal)
    params = {
        "client_id": client_id,
        "redirect_uri": REDIRECT,
        "response_type": "code",
        "code_challenge": "x" * 43,
        "code_challenge_method": "S256",
    }
    r = await portal.get("/oauth/authorize", params=params)
    assert r.status_code == 302 and r.headers["location"].startswith("/auth/login?next=")
    r = await portal.get(r.headers["location"])
    assert r.headers["location"].startswith("/login/?next=%2Foauth%2Fauthorize")
    r = await portal.get(r.headers["location"].replace("/login/", "/auth/google"))
    state = parse_qs(urlsplit(r.headers["location"]).query)["state"][0]
    portal.idp.codes["c1"] = IdentityProfile(
        workos_user_id=f"user_{uuid.uuid4().hex}", email="n@example.com"
    )
    r = await portal.get("/auth/callback", params={"code": "c1", "state": state})
    assert r.status_code == 302 and r.headers["location"].startswith("/oauth/authorize?")


async def test_bad_client_or_redirect_never_redirects(portal):
    await new_user(portal)
    r = await portal.get("/oauth/authorize", params={"client_id": "gmc_unknown"})
    assert r.status_code == 400 and "not registered" in r.text
    client_id = await register(portal)
    r = await portal.get(
        "/oauth/authorize",
        params={"client_id": client_id, "redirect_uri": "https://evil.example/cb"},
    )
    assert r.status_code == 400 and "location" not in r.headers


async def test_missing_pkce_is_an_error_redirect(portal):
    await new_user(portal)
    client_id = await register(portal)
    r = await portal.get(
        "/oauth/authorize",
        params={"client_id": client_id, "redirect_uri": REDIRECT, "response_type": "code"},
    )
    assert r.status_code == 303
    q = parse_qs(urlsplit(r.headers["location"]).query)
    assert q["error"] == ["invalid_request"] and q["iss"] == ["http://testserver"]


async def test_deny(portal):
    ws = await new_user(portal)
    client_id = await register(portal)
    query, _ = await authorize(portal, client_id, ws, decision="deny")
    assert query["error"] == "access_denied" and "code" not in query


async def test_cannot_grant_someone_elses_workspace(portal):
    other_ws = await new_user(portal, "Other")
    await new_user(portal, "Mine")
    client_id = await register(portal)
    with pytest.raises(AssertionError):
        await authorize(portal, client_id, other_ws)


async def test_registration_rejects_bad_redirects(portal):
    r = await portal.post("/oauth/register", json={"redirect_uris": ["http://evil.example/cb"]})
    assert r.status_code == 400 and r.json()["error"] == "invalid_redirect_uri"
    # A client asking for a secret is registered as public all the same.
    r = await portal.post(
        "/oauth/register",
        json={"redirect_uris": [REDIRECT], "token_endpoint_auth_method": "client_secret_basic"},
    )
    assert r.status_code == 201 and r.json()["token_endpoint_auth_method"] == "none"


# --- tokens --------------------------------------------------------------------------


async def test_code_exchange_checks(portal):
    ws = await new_user(portal)
    client_id = await register(portal)
    query, verifier = await authorize(portal, client_id, ws)
    r = await exchange(portal, client_id, query["code"], "wrong" + verifier)
    assert r.json()["error"] == "invalid_grant"
    # The failed attempt used the code up.
    r = await exchange(portal, client_id, query["code"], verifier)
    assert r.json()["error"] == "invalid_grant"

    query, verifier = await authorize(portal, client_id, ws)
    r = await exchange(portal, client_id, query["code"], verifier, resource="https://other/mcp")
    assert r.json()["error"] == "invalid_target"

    query, verifier = await authorize(portal, client_id, ws)
    other_client = await register(portal)
    r = await exchange(portal, other_client, query["code"], verifier)
    assert r.json()["error"] == "invalid_grant"


async def test_code_reuse_revokes_tokens(portal):
    ws = await new_user(portal)
    client_id = await register(portal)
    query, verifier = await authorize(portal, client_id, ws)
    first = (await exchange(portal, client_id, query["code"], verifier)).json()
    again = await exchange(portal, client_id, query["code"], verifier)
    assert again.json()["error"] == "invalid_grant"
    async with mcp_client() as c:
        assert (await rpc(c, first["access_token"], "tools/list")).status_code == 401


async def test_refresh_rotates(portal):
    ws = await new_user(portal)
    client_id, tok = await connect(portal, ws)
    form = {
        "grant_type": "refresh_token",
        "client_id": client_id,
        "refresh_token": tok["refresh_token"],
    }
    r = await portal.post("/oauth/token", data=form)
    assert r.status_code == 200
    new = r.json()
    assert new["refresh_token"] != tok["refresh_token"]
    assert (await portal.post("/oauth/token", data=form)).json()["error"] == "invalid_grant"
    async with mcp_client() as c:
        assert (await rpc(c, new["access_token"], "tools/list")).status_code == 200


async def test_revoke_endpoint(portal):
    ws = await new_user(portal)
    _, tok = await connect(portal, ws)
    assert (await portal.post("/oauth/revoke", data={"token": tok["refresh_token"]})).is_success
    async with mcp_client() as c:
        assert (await rpc(c, tok["access_token"], "tools/list")).status_code == 401


# --- CIMD (ChatGPT) --------------------------------------------------------------------


async def test_cimd_client(portal, monkeypatch):
    fetched = []

    async def fake_fetch(url):
        fetched.append(url)
        return {
            "client_id": CHATGPT_ID,
            "client_name": "ChatGPT",
            "redirect_uris": [CHATGPT_REDIRECT],
            # What ChatGPT's document declares; we use PKCE without client auth.
            "token_endpoint_auth_method": "private_key_jwt",
            "jwks_uri": "https://chatgpt.com/oauth/jwks.json",
        }

    monkeypatch.setattr(clients, "fetch_metadata_document", fake_fetch)
    ws = await new_user(portal)
    query, verifier = await authorize(portal, CHATGPT_ID, ws, redirect=CHATGPT_REDIRECT)
    r = await exchange(portal, CHATGPT_ID, query["code"], verifier, redirect=CHATGPT_REDIRECT)
    assert r.status_code == 200
    assert fetched == [CHATGPT_ID]  # cached after the first fetch

    listed = (await portal.get(f"/api/workspaces/{ws}/ai-connections")).json()
    assert listed["mcp_url"] == get_settings().mcp_resource
    assert [(c["app_name"], c["client_host"]) for c in listed["connections"]] == [
        ("ChatGPT", "chatgpt.com")
    ]


CLAUDE_CODE_ID = "https://claude.ai/oauth/claude-code-client-metadata"


async def test_cimd_claude_code_loopback_any_port(portal, monkeypatch):
    # Claude Code registers port-less loopback URIs and listens on a random port.
    async def fake_fetch(url):
        return {
            "client_id": CLAUDE_CODE_ID,
            "client_name": "Claude Code",
            "redirect_uris": ["http://localhost/callback", "http://127.0.0.1/callback"],
            "token_endpoint_auth_method": "none",
        }

    monkeypatch.setattr(clients, "fetch_metadata_document", fake_fetch)
    ws = await new_user(portal)
    redirect = "http://localhost:3118/callback"
    query, verifier = await authorize(portal, CLAUDE_CODE_ID, ws, redirect=redirect)
    r = await exchange(portal, CLAUDE_CODE_ID, query["code"], verifier, redirect=redirect)
    assert r.status_code == 200


def test_redirect_uri_registered():
    ok = clients.redirect_uri_registered
    loopback = ["http://localhost/callback", "http://127.0.0.1/callback"]
    assert ok("http://localhost:3118/callback", loopback)
    assert ok("http://127.0.0.1:55001/callback", loopback)
    assert not ok("http://localhost:3118/other", loopback)
    assert not ok("http://localhost:3118/callback?x=1", loopback)
    assert not ok("http://evil.example:3118/callback", ["http://evil.example/callback"])
    assert not ok(
        "https://claude.ai:444/api/mcp/auth_callback", ["https://claude.ai/api/mcp/auth_callback"]
    )
    assert ok(
        "https://claude.ai/api/mcp/auth_callback", ["https://claude.ai/api/mcp/auth_callback"]
    )
    assert not ok(None, loopback)


async def test_cimd_document_must_match(portal, monkeypatch):
    async def fake_fetch(url):
        return {"client_id": "https://elsewhere.example/c.json", "redirect_uris": [REDIRECT]}

    monkeypatch.setattr(clients, "fetch_metadata_document", fake_fetch)
    await new_user(portal)
    client_id = f"https://app.example/{uuid.uuid4().hex}/client.json"
    r = await portal.get("/oauth/authorize", params={"client_id": client_id})
    assert r.status_code == 400 and "different client_id" in r.text


async def test_cimd_refuses_private_hosts():
    with pytest.raises(clients.ClientError):
        await clients.fetch_metadata_document("https://127.0.0.1/client.json")
    with pytest.raises(clients.ClientError):
        await clients.fetch_metadata_document("http://example.com/client.json")


# --- MCP tools -------------------------------------------------------------------------


async def test_tools_list_annotations(portal):
    ws = await new_user(portal)
    _, tok = await connect(portal, ws)
    async with mcp_client() as c:
        r = await rpc(c, tok["access_token"], "tools/list")
    tools = {t["name"]: t for t in r.json()["result"]["tools"]}
    assert set(tools) == {
        "get_account_overview",
        "get_performance_summary",
        "get_performance_trend",
        "get_performance_report",
        "get_insights",
        "get_goal_progress",
        "get_performance_breakdown",
        "find_campaigns_and_ads",
        "get_store_sales",
        "get_top_products",
        "get_website_traffic",
        "get_search_performance",
        "get_metric_definitions",
    }
    for t in tools.values():
        a = t["annotations"]
        assert (a["readOnlyHint"], a["destructiveHint"], a["openWorldHint"]) == (
            True,
            False,
            False,
        )
        assert t["_meta"]["securitySchemes"] == [{"type": "oauth2", "scopes": ["analytics.read"]}]
        assert t["description"]


async def test_tool_without_accounts_explains(portal):
    ws = await new_user(portal)
    _, tok = await connect(portal, ws)
    async with mcp_client() as c:
        result = await call_tool(c, tok["access_token"], "get_performance_summary")
        store = await call_tool(c, tok["access_token"], "get_store_sales")
    assert result["isError"] is True
    assert "No Google Ads or Meta Ads accounts" in result["content"][0]["text"]
    assert store["isError"] is True
    assert "No Shopify store is connected" in store["content"][0]["text"]


async def test_revoking_in_portal_stops_the_token(portal):
    ws = await new_user(portal)
    _, tok = await connect(portal, ws)
    listed = (await portal.get(f"/api/workspaces/{ws}/ai-connections")).json()["connections"]
    assert len(listed) == 1
    assert (await portal.delete(f"/api/ai-connections/{listed[0]['id']}")).status_code == 204
    assert (await portal.get(f"/api/workspaces/{ws}/ai-connections")).json()["connections"] == []
    async with mcp_client() as c:
        assert (await rpc(c, tok["access_token"], "tools/list")).status_code == 401


async def test_cannot_list_or_revoke_other_users_connections(portal):
    ws = await new_user(portal)
    await connect(portal, ws)
    conn_id = (await portal.get(f"/api/workspaces/{ws}/ai-connections")).json()["connections"][0][
        "id"
    ]
    await new_user(portal, "Someone else")
    assert (await portal.get(f"/api/workspaces/{ws}/ai-connections")).status_code == 404
    assert (await portal.delete(f"/api/ai-connections/{conn_id}")).status_code == 404


async def test_tools_answer_from_the_metrics_layer(portal):
    _, tok = await connect(portal, await seed_metrics(portal))
    period = {"start_date": str(D0), "end_date": str(D1)}
    async with mcp_client() as c:
        token = tok["access_token"]
        summary = await call_tool(c, token, "get_performance_summary", period)
        report = await call_tool(
            c,
            token,
            "get_performance_report",
            {**period, "level": "campaign", "accounts": ["111-000-0011"], "limit": 5},
        )
        overview = await call_tool(c, token, "get_account_overview")
        breakdown = await call_tool(
            c, token, "get_performance_breakdown", {**period, "dimension": "device"}
        )
        found = await call_tool(c, token, "find_campaigns_and_ads", {"query": "brand"})
        bad = await call_tool(
            c, token, "get_performance_report", {"level": "campaign", "accounts": ["999"]}
        )

    s = summary["structuredContent"]
    assert summary["isError"] is False
    assert s["workspace"] == {"name": "Metrics shop"}  # no internal ids
    assert s["totals"] is None  # USD and EUR are never added together
    assert {r["currency"] for r in s["results"]} == {"USD", "EUR"}
    usd = next(r for r in s["results"] if r["currency"] == "USD")
    assert usd["cost"]["current"] == 450.0  # 30 days x (5 + 10)
    assert s["data_quality"]["status"] == "partial"  # the previous period has no data
    assert s["warnings"]

    rows = report["structuredContent"]["results"]
    assert [r["campaign"] for r in rows] == ["PMax All", "Brand Search"]
    assert report["structuredContent"]["currency"] == "USD"

    accounts = overview["structuredContent"]["results"]
    assert {a["account"] for a in accounts} == {"111-000-0011", "222-000-0022"}
    assert all(a["today"] for a in accounts)

    devices = [r["segment"] for r in breakdown["structuredContent"]["results"]]
    assert set(devices) == {"MOBILE", "DESKTOP"}
    assert [r["name"] for r in found["structuredContent"]["results"]] == ["Brand Search"]
    assert bad["isError"] is True and "Not found" in bad["content"][0]["text"]


async def test_client_id_in_basic_auth_header(portal):
    ws = await new_user(portal)
    client_id = await register(portal)
    query, verifier = await authorize(portal, client_id, ws)
    basic = base64.b64encode(f"{client_id}:unused-secret".encode()).decode()
    r = await portal.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": query["code"],
            "redirect_uri": REDIRECT,
            "code_verifier": verifier,
        },
        headers={"Authorization": f"Basic {basic}"},
    )
    assert r.status_code == 200, r.text
