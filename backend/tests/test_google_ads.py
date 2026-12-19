"""Google Ads connection: OAuth, account discovery (manager accounts too), account
selection, reconnect and disconnect, with a fake Google in place of the real one."""

from __future__ import annotations

import json
import uuid
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from sqlalchemy import select, text
from test_api import FakeIdP, sign_in

from getmatics.app_service.main import create_app
from getmatics.config import get_settings
from getmatics.db import system_session, tenant_session
from getmatics.integrations import crypto
from getmatics.integrations.google_ads.discovery import discover_accounts
from getmatics.integrations.google_ads.gateway import (
    ADWORDS_SCOPE,
    GoogleAdsApiError,
    GoogleAdsRest,
    ReconnectNeeded,
    TokenGrant,
)
from getmatics.integrations.models import IntegrationCredential
from getmatics.seed import SEED
from getmatics.tenancy.models import (
    OrganizationMember,
    Role,
    User,
    WorkspaceMember,
    WorkspaceRole,
)

MANAGER, CLIENT_A, CLIENT_B, SUB_MANAGER, CLIENT_C, CANCELLED = (
    1110000001,
    2220000002,
    3330000003,
    4440000004,
    5550000005,
    9990000009,
)


def _client_row(cid, name, level, manager=False, status="ENABLED", currency="USD"):
    return {
        "customerClient": {
            "id": str(cid),
            "descriptiveName": name,
            "currencyCode": currency,
            "timeZone": "America/New_York",
            "manager": manager,
            "testAccount": False,
            "status": status,
            "level": str(level),
        }
    }


HIERARCHY = {
    MANAGER: [
        _client_row(MANAGER, "Agency MCC", 0, manager=True),
        _client_row(CLIENT_A, "Store A", 1),
        _client_row(CLIENT_B, "Store B", 1, currency="EUR"),
        _client_row(SUB_MANAGER, "Sub MCC", 1, manager=True),
        _client_row(CLIENT_C, "Store C", 2),
    ],
    CLIENT_A: [_client_row(CLIENT_A, "Store A", 0)],
}


def _not_enabled() -> GoogleAdsApiError:
    return GoogleAdsApiError("not active", ["CUSTOMER_NOT_ENABLED"], 403)


class FakeGoogle:
    """Implements the GoogleAdsGateway protocol in memory."""

    def __init__(self):
        self.roots = [CLIENT_A, MANAGER, CANCELLED]
        self.codes: dict[str, TokenGrant] = {}
        self.revoked: list[str] = []
        self.dead_tokens: set[str] = set()
        self.project_error: GoogleAdsApiError | None = None
        self.searches: list[tuple[int, int | None]] = []

    def authorization_url(self, state, login_hint=None):
        return f"https://accounts.google.test/auth?state={state}"

    def issue(self, scopes=("openid", "email", ADWORDS_SCOPE)) -> str:
        code = uuid.uuid4().hex
        self.codes[code] = TokenGrant(
            refresh_token=f"refresh-{code}",
            access_token=f"access-{code}",
            scopes=frozenset(scopes),
            email="ads.owner@example.com",
        )
        return code

    async def exchange_code(self, code):
        return self.codes.pop(code)

    async def access_token(self, refresh_token):
        if refresh_token in self.dead_tokens:
            raise ReconnectNeeded("Please reconnect Google Ads.")
        return "access-" + refresh_token

    async def revoke(self, token):
        self.revoked.append(token)

    async def list_accessible_customers(self, access_token):
        return list(self.roots)

    async def search(self, access_token, customer_id, login_customer_id, query):
        self.searches.append((customer_id, login_customer_id))
        if self.project_error:
            raise self.project_error
        if customer_id == CANCELLED:
            raise _not_enabled()
        return HIERARCHY[customer_id]


# --- discovery (no database) ----------------------------------------------------


async def test_discovery_walks_manager_hierarchy():
    google = FakeGoogle()
    result = await discover_accounts(google, "token")
    by_id = {a.customer_id: a for a in result.accounts}
    assert set(by_id) == {MANAGER, CLIENT_A, CLIENT_B, SUB_MANAGER, CLIENT_C}
    # Store A is reachable directly and through the MCC: the MCC path wins.
    assert by_id[CLIENT_A].login_customer_id == MANAGER
    assert by_id[CLIENT_A].manager_customer_id == MANAGER
    assert by_id[CLIENT_C].login_customer_id == MANAGER and by_id[CLIENT_C].level == 2
    assert by_id[MANAGER].is_manager and by_id[MANAGER].manager_customer_id is None
    assert by_id[CLIENT_B].currency_code == "EUR"
    assert CANCELLED in result.skipped
    # Each root is queried with itself as login-customer-id.
    assert all(cid == login for cid, login in google.searches)


async def test_discovery_stops_on_project_level_error():
    google = FakeGoogle()
    google.project_error = GoogleAdsApiError(
        "no access", ["CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION"], 403
    )
    with pytest.raises(GoogleAdsApiError):
        await discover_accounts(google, "token")


# --- REST client against a mocked Google ------------------------------------------


def _rest(handler) -> GoogleAdsRest:
    return GoogleAdsRest(
        get_settings(), http=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )


def test_authorization_url_asks_for_offline_ads_access():
    url = _rest(lambda r: httpx.Response(500)).authorization_url("nonce1")
    q = parse_qs(urlparse(url).query)
    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert ADWORDS_SCOPE in q["scope"][0].split()
    assert q["access_type"] == ["offline"] and q["prompt"] == ["consent"]
    assert q["redirect_uri"] == ["http://testserver/integrations/google-ads/callback"]
    assert q["state"] == ["nonce1"]


async def test_rest_search_paginates_and_sends_no_developer_token():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = json.loads(request.content)
        if "pageToken" not in body:
            return httpx.Response(200, json={"results": [{"a": 1}], "nextPageToken": "p2"})
        return httpx.Response(200, json={"results": [{"a": 2}]})

    rows = await _rest(handler).search("tok", 2220000002, 1110000001, "SELECT x FROM y")
    assert rows == [{"a": 1}, {"a": 2}]
    assert seen[0].url.path == "/v26/customers/2220000002/googleAds:search"
    assert seen[0].headers["login-customer-id"] == "1110000001"
    assert seen[0].headers["authorization"] == "Bearer tok"
    assert "developer-token" not in seen[0].headers


async def test_rest_maps_google_errors():
    body = {
        "error": {
            "code": 403,
            "status": "PERMISSION_DENIED",
            "details": [
                {
                    "@type": "type.googleapis.com/google.ads.googleads.v26.errors.GoogleAdsFailure",
                    "errors": [
                        {
                            "errorCode": {
                                "authorizationError": "CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION"
                            }
                        }
                    ],
                }
            ],
        }
    }
    with pytest.raises(GoogleAdsApiError) as info:
        await _rest(lambda r: httpx.Response(403, json=body)).list_accessible_customers("tok")
    assert info.value.fatal and "Explorer access" in str(info.value)

    bad = _rest(lambda r: httpx.Response(400, json={"error": "invalid_grant"}))
    with pytest.raises(ReconnectNeeded):
        await bad.access_token("refresh")


async def test_rest_exchange_reads_scopes_and_email():
    import base64

    claims = base64.urlsafe_b64encode(json.dumps({"email": "x@y.com"}).encode()).decode()
    ok = {
        "access_token": "a",
        "refresh_token": "r",
        "scope": f"openid {ADWORDS_SCOPE}",
        "id_token": f"h.{claims.rstrip('=')}.s",
    }
    grant = await _rest(lambda r: httpx.Response(200, json=ok)).exchange_code("c")
    assert grant.email == "x@y.com" and ADWORDS_SCOPE in grant.scopes and grant.refresh_token == "r"


def test_crypto_round_trip():
    secret = "1//refresh-token-value"
    blob = crypto.encrypt(secret)
    assert secret.encode() not in blob and crypto.decrypt(blob) == secret


# --- end to end through the API (needs the database) ------------------------------


@pytest.fixture
def google():
    return FakeGoogle()


@pytest.fixture
async def client(google):
    idp = FakeIdP()
    app = create_app(identity_provider=idp, google_ads=google)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as c:
        c.idp = idp
        yield c


async def _new_workspace(client) -> str:
    await sign_in(client, client.idp, f"user_{uuid.uuid4().hex}", "owner@example.com")
    org = (await client.post("/api/organizations", json={"name": "Shop"})).json()
    return org["workspaces"][0]["id"]


async def _connect(client, google, ws_id, scopes=None):
    r = await client.get("/integrations/google-ads/connect", params={"workspace_id": ws_id})
    assert r.status_code == 302, r.text
    nonce = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    code = google.issue(scopes) if scopes else google.issue()
    return await client.get(
        "/integrations/google-ads/callback", params={"code": code, "state": nonce}
    )


@pytest.mark.usefixtures("database")
async def test_connect_select_refresh_disconnect(client, google):
    ws_id = await _new_workspace(client)
    status = (await client.get(f"/api/workspaces/{ws_id}/google-ads")).json()
    assert status["status"] == "not_connected" and status["can_manage"]
    assert status["configured"] and status["missing_settings"] == []

    r = await _connect(client, google, ws_id)
    assert r.status_code == 302
    assert r.headers["location"] == f"/app/workspace/?id={ws_id}&google_ads=connected"

    conn = (await client.get(f"/api/workspaces/{ws_id}/google-ads")).json()
    assert conn["status"] == "connected" and conn["google_email"] == "ads.owner@example.com"
    accounts = {a["customer_id"]: a for a in conn["accounts"]}
    assert set(accounts) == {
        "111-000-0001",
        "222-000-0002",
        "333-000-0003",
        "444-000-0004",
        "555-000-0005",
    }
    assert not accounts["111-000-0001"]["selectable"] and accounts["222-000-0002"]["selectable"]
    assert all(not a["selected"] and a["history_months"] == 6 for a in conn["accounts"])
    me = (await client.get("/api/me")).json()
    assert me["organizations"][0]["workspaces"][0]["google_ads_status"] == "connected"

    # The refresh token is stored encrypted, and only system sessions can read it.
    async with system_session() as s:
        cred = await s.scalar(
            select(IntegrationCredential).where(
                IntegrationCredential.organization_id == uuid.UUID(conn["organization_id"])
            )
        )
    assert cred is not None and b"refresh-" not in cred.refresh_token_encrypted
    refresh_token = crypto.decrypt(cred.refresh_token_encrypted)
    assert refresh_token.startswith("refresh-")

    # Choose accounts and history.
    url = f"/api/workspaces/{ws_id}/google-ads/accounts"
    r = await client.put(
        url,
        json={
            "accounts": [
                {"customer_id": "222-000-0002", "selected": True, "history_months": 6},
                {"customer_id": "5550000005", "selected": True, "history_months": 48},
            ]
        },
    )
    assert r.status_code == 200, r.text
    picked = {a["customer_id"]: a["history_months"] for a in r.json()["accounts"] if a["selected"]}
    assert picked == {"222-000-0002": 6, "555-000-0005": 48}

    bad = [
        {"customer_id": "111-000-0001", "selected": True},  # manager
        {"customer_id": "222-000-0002", "selected": True, "history_months": 49},
        {"customer_id": "123-123-1234", "selected": True},  # unknown
        {"customer_id": "not-a-number", "selected": True},
    ]
    for item in bad:
        assert (await client.put(url, json={"accounts": [item]})).status_code == 422, item

    # Access to Store B is removed at Google: refresh marks it inaccessible.
    HIERARCHY_BACKUP = list(HIERARCHY[MANAGER])
    try:
        HIERARCHY[MANAGER] = [
            r for r in HIERARCHY[MANAGER] if r["customerClient"]["id"] != str(CLIENT_B)
        ]
        r = await client.post(f"/api/workspaces/{ws_id}/google-ads/refresh")
        accounts = {a["customer_id"]: a for a in r.json()["accounts"]}
        assert not accounts["333-000-0003"]["accessible"]
        assert accounts["222-000-0002"]["selected"]  # selection kept for the others
    finally:
        HIERARCHY[MANAGER] = HIERARCHY_BACKUP

    # The user revokes access at Google: the next refresh asks to reconnect.
    google.dead_tokens.add(refresh_token)
    r = await client.post(f"/api/workspaces/{ws_id}/google-ads/refresh")
    assert r.json()["status"] == "needs_reconnect" and "reconnect" in r.json()["last_error"]

    # Reconnecting fixes it and keeps the selection.
    await _connect(client, google, ws_id)
    conn = (await client.get(f"/api/workspaces/{ws_id}/google-ads")).json()
    assert conn["status"] == "connected" and conn["last_error"] is None
    assert any(a["selected"] for a in conn["accounts"])

    # Disconnect: revoked at Google, credential deleted, nothing selected.
    login = conn["logins"][0]["id"]
    r = await client.delete(f"/api/workspaces/{ws_id}/google-ads/logins/{login}")
    assert r.json()["status"] == "disconnected"
    assert not any(a["selected"] for a in r.json()["accounts"])
    assert google.revoked and google.revoked[-1].startswith("refresh-")
    async with system_session() as s:
        n = await s.scalar(
            text("SELECT count(*) FROM integration_credentials WHERE organization_id = :o"),
            {"o": conn["organization_id"]},
        )
    assert n == 0


@pytest.mark.usefixtures("database")
async def test_missing_ads_scope_is_rejected(client, google):
    ws_id = await _new_workspace(client)
    r = await _connect(client, google, ws_id, scopes=("openid", "email"))
    assert r.headers["location"].endswith("google_ads_error=scope")
    assert google.revoked
    status = (await client.get(f"/api/workspaces/{ws_id}/google-ads")).json()
    assert status["status"] == "not_connected"


@pytest.mark.usefixtures("database")
async def test_project_without_api_access_shows_error(client, google):
    google.project_error = GoogleAdsApiError(
        "Apply for Explorer access", ["CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION"], 403
    )
    ws_id = await _new_workspace(client)
    await _connect(client, google, ws_id)
    status = (await client.get(f"/api/workspaces/{ws_id}/google-ads")).json()
    assert status["status"] == "error" and "Explorer" in status["last_error"]


@pytest.mark.usefixtures("database")
async def test_cancelled_and_forged_callbacks(client, google):
    ws_id = await _new_workspace(client)
    r = await client.get("/integrations/google-ads/connect", params={"workspace_id": ws_id})
    nonce = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    r = await client.get(
        "/integrations/google-ads/callback", params={"error": "access_denied", "state": nonce}
    )
    assert r.headers["location"].endswith("google_ads_error=cancelled")
    r = await client.get(
        "/integrations/google-ads/callback", params={"code": google.issue(), "state": "forged"}
    )
    assert r.status_code == 400


@pytest.mark.usefixtures("database")
async def test_other_tenant_cannot_see_or_change_connection(client, google):
    ws_id = await _new_workspace(client)
    await _connect(client, google, ws_id)
    conn = (await client.get(f"/api/workspaces/{ws_id}/google-ads")).json()
    org_id, login = conn["organization_id"], conn["logins"][0]["id"]

    alpha = SEED[0]
    await sign_in(client, client.idp, alpha["user"][0], alpha["user"][1])
    base = f"/api/workspaces/{ws_id}/google-ads"
    assert (await client.get(base)).status_code == 404
    assert (await client.post(base + "/refresh")).status_code == 404
    assert (await client.delete(f"{base}/logins/{login}")).status_code == 404
    r = await client.put(base + "/accounts", json={"accounts": []})
    assert r.status_code == 404
    r = await client.get("/integrations/google-ads/connect", params={"workspace_id": ws_id})
    assert r.status_code == 404

    async with tenant_session(alpha["user_id"]) as s:
        assert (
            await s.execute(
                text("SELECT count(*) FROM integrations WHERE organization_id = :o"),
                {"o": org_id},
            )
        ).scalar() == 0
        assert (
            await s.execute(
                text("SELECT count(*) FROM ad_accounts WHERE organization_id = :o"),
                {"o": org_id},
            )
        ).scalar() == 0
        # Even its own credentials are invisible to a tenant session.
        assert (await s.execute(text("SELECT count(*) FROM integration_credentials"))).scalar() == 0


@pytest.mark.usefixtures("database")
async def test_analyst_can_view_but_not_manage(client, google):
    alpha = SEED[0]
    ws_id = alpha["workspaces"][0][0]
    analyst_id = uuid.uuid4()
    workos_id = f"user_{uuid.uuid4().hex}"
    async with system_session() as s:
        s.add(User(id=analyst_id, workos_user_id=workos_id, email="analyst@example.com"))
        await s.flush()
        s.add(
            OrganizationMember(
                organization_id=alpha["org_id"], user_id=analyst_id, role=Role.MEMBER
            )
        )
        s.add(WorkspaceMember(workspace_id=ws_id, user_id=analyst_id, role=WorkspaceRole.ANALYST))

    await sign_in(client, client.idp, workos_id, "analyst@example.com")
    conn = (await client.get(f"/api/workspaces/{ws_id}/google-ads")).json()
    assert conn["status"] == "not_connected" and not conn["can_manage"]
    r = await client.get("/integrations/google-ads/connect", params={"workspace_id": str(ws_id)})
    assert r.status_code == 403


def test_missing_settings_lists_names_only():
    from getmatics.config import Settings

    s = Settings(
        google_oauth_client_id="id", google_oauth_client_secret="", credentials_encryption_key=" "
    )
    assert s.google_ads_missing_settings == [
        "GOOGLE_OAUTH_CLIENT_SECRET",
        "CREDENTIALS_ENCRYPTION_KEY",
    ]
    assert not s.google_ads_configured
    assert get_settings().google_ads_missing_settings == []
