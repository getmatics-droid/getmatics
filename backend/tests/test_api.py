"""Portal API end to end, with a fake identity provider in place of WorkOS."""

import uuid
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from getmatics.app_service.main import create_app
from getmatics.auth.workos import AuthError, AuthResult, WorkOSAuthKit
from getmatics.config import get_settings
from getmatics.seed import SEED
from getmatics.tenancy.service import IdentityProfile

pytestmark = pytest.mark.usefixtures("database")


class FakeIdP:
    def __init__(self):
        self.codes: dict[str, IdentityProfile] = {}

    def authorization_url(self, state: str) -> str:
        return f"https://idp.test/authorize?state={state}"

    async def authenticate(self, code: str) -> AuthResult:
        if code not in self.codes:
            raise AuthError("bad code")
        return AuthResult(profile=self.codes[code], workos_session_id="session_123")

    def logout_url(self, workos_session_id: str, return_to: str) -> str:
        return f"https://idp.test/logout?sid={workos_session_id}"


@pytest.fixture
def idp():
    return FakeIdP()


@pytest.fixture
async def client(idp):
    app = create_app(identity_provider=idp)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


async def sign_in(client, idp, workos_user_id: str, email: str, verified: bool = True) -> None:
    code = uuid.uuid4().hex
    idp.codes[code] = IdentityProfile(
        workos_user_id=workos_user_id, email=email, email_verified=verified
    )
    r = await client.get("/auth/login")
    assert r.status_code == 302
    state = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    r = await client.get("/auth/callback", params={"code": code, "state": state})
    assert r.status_code == 302 and r.headers["location"] == "/app/"


async def test_health(client):
    assert (await client.get("/healthz")).json()["status"] == "ok"
    assert (await client.get("/readyz")).status_code == 200


async def test_api_requires_sign_in(client):
    assert (await client.get("/api/me")).status_code == 401
    assert (await client.post("/api/organizations", json={"name": "x"})).status_code == 401


async def test_callback_with_bad_state_restarts_sign_in_once(client, idp):
    await client.get("/auth/login")
    r = await client.get("/auth/callback", params={"code": "c", "state": "wrong"})
    assert r.status_code == 302 and r.headers["location"] == "/auth/login"
    # Still wrong on the retry: explain instead of looping.
    r = await client.get("/auth/callback", params={"code": "c", "state": "wrong"})
    assert r.status_code == 400 and "Sign-in did not complete" in r.text
    assert (await client.get("/api/me")).status_code == 401


async def test_retry_completes_sign_in(client, idp):
    r = await client.get("/auth/callback", params={"code": "c", "state": "stale"})
    assert r.headers["location"] == "/auth/login"
    await sign_in(client, idp, f"user_{uuid.uuid4().hex}", "retry@example.com")
    assert (await client.get("/api/me")).status_code == 200


async def test_other_host_redirects_to_app_base_url(idp):
    app = create_app(identity_provider=idp)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8000"
    ) as c:
        r = await c.get("/auth/login", params={"x": "1"})
        assert r.status_code == 307
        assert r.headers["location"] == "http://testserver/auth/login?x=1"
        assert (await c.get("/healthz")).status_code == 200
        # Behind a tunnel that rewrites Host, X-Forwarded-Host carries the public host.
        r = await c.get("/auth/login", headers={"X-Forwarded-Host": "testserver"})
        assert r.status_code == 302


async def test_callback_rejects_missing_state_cookie(idp):
    app = create_app(identity_provider=idp)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as c:
        r = await c.get("/auth/callback", params={"code": "c", "state": "s"})
        assert r.status_code == 302 and r.headers["location"] == "/auth/login"


async def test_callback_with_unknown_code_fails(client, idp):
    r = await client.get("/auth/login")
    state = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    r = await client.get("/auth/callback", params={"code": "nope", "state": state})
    assert r.status_code == 401


async def test_sign_in_create_business_and_workspace(client, idp):
    await sign_in(client, idp, f"user_{uuid.uuid4().hex}", "new@example.com")

    me = (await client.get("/api/me")).json()
    assert me["email"] == "new@example.com" and me["organizations"] == []

    r = await client.post("/api/organizations", json={"name": "  Delta Shop  "})
    assert r.status_code == 201
    org = r.json()
    assert org["name"] == "Delta Shop" and org["role"] == "owner"
    assert [w["name"] for w in org["workspaces"]] == ["Delta Shop"]

    r = await client.post(f"/api/organizations/{org['id']}/workspaces", json={"name": "EU"})
    assert r.status_code == 201
    ws = r.json()
    assert (await client.get(f"/api/workspaces/{ws['id']}")).json()["name"] == "EU"

    me = (await client.get("/api/me")).json()
    assert [w["name"] for w in me["organizations"][0]["workspaces"]] == ["Delta Shop", "EU"]


async def test_blank_names_rejected(client, idp):
    await sign_in(client, idp, f"user_{uuid.uuid4().hex}", "blank@example.com")
    assert (await client.post("/api/organizations", json={"name": "   "})).status_code == 422


async def test_seeded_user_cannot_reach_other_tenant(client, idp):
    alpha, bravo = SEED
    await sign_in(client, idp, alpha["user"][0], alpha["user"][1])
    me = (await client.get("/api/me")).json()
    assert [o["id"] for o in me["organizations"]] == [str(alpha["org_id"])]

    bravo_ws = bravo["workspaces"][0][0]
    assert (await client.get(f"/api/workspaces/{bravo_ws}")).status_code == 404
    r = await client.post(f"/api/organizations/{bravo['org_id']}/workspaces", json={"name": "x"})
    assert r.status_code == 404


async def test_logout_clears_session(client, idp):
    await sign_in(client, idp, f"user_{uuid.uuid4().hex}", "bye@example.com")
    r = await client.get("/auth/logout")
    assert r.status_code == 302 and "sid=session_123" in r.headers["location"]
    assert (await client.get("/api/me")).status_code == 401


def test_workos_authorization_url():
    url = WorkOSAuthKit(get_settings()).authorization_url("abc")
    q = parse_qs(urlparse(url).query)
    assert url.startswith("https://api.workos.com/user_management/authorize?")
    assert q["provider"] == ["authkit"] and q["state"] == ["abc"]
    assert q["redirect_uri"] == ["http://testserver/auth/callback"]


async def test_workos_authenticate_parses_user():
    import base64
    import json

    claims = base64.urlsafe_b64encode(json.dumps({"sid": "sess_1"}).encode()).decode().rstrip("=")

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["grant_type"] == "authorization_code" and body["code"] == "c1"
        return httpx.Response(
            200,
            json={
                "user": {"id": "user_1", "email": "a@b.com", "first_name": "A"},
                "access_token": f"h.{claims}.s",
            },
        )

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    result = await WorkOSAuthKit(get_settings(), http=http).authenticate("c1")
    assert result.profile.workos_user_id == "user_1" and result.workos_session_id == "sess_1"

    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(400)))
    with pytest.raises(AuthError):
        await WorkOSAuthKit(get_settings(), http=http).authenticate("bad")


async def test_callback_accepts_html_escaped_ampersand(client, idp):
    code = uuid.uuid4().hex
    idp.codes[code] = IdentityProfile(workos_user_id=f"user_{uuid.uuid4().hex}", email="a@b.c")
    r = await client.get("/auth/login")
    state = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    r = await client.get(f"/auth/callback?code={code}&amp;state={state}")
    assert r.status_code == 302 and r.headers["location"] == "/app/"


async def test_failure_page_says_why(idp):
    app = create_app(identity_provider=idp)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as c:
        await c.get("/auth/callback", params={"code": "c", "state": "s"})
        r = await c.get("/auth/callback", params={"code": "c", "state": "s"})
    assert r.status_code == 400 and "No sign-in cookie reached the app" in r.text


@pytest.fixture
def relink(monkeypatch):
    monkeypatch.setenv("WORKOS_RELINK_BY_EMAIL", "true")
    get_settings.cache_clear()
    yield
    monkeypatch.delenv("WORKOS_RELINK_BY_EMAIL")
    get_settings.cache_clear()


async def test_new_workos_id_with_same_verified_email_keeps_the_account(client, idp, relink):
    """Moving WorkOS environments gives everyone a new user id; a verified email
    relinks the existing account (and its organizations) instead of starting empty."""
    email = f"move-{uuid.uuid4().hex[:6]}@example.com"
    await sign_in(client, idp, f"user_staging_{uuid.uuid4().hex}", email)
    org = (await client.post("/api/organizations", json={"name": "Moved shop"})).json()
    await client.get("/auth/logout")

    await sign_in(client, idp, f"user_prod_{uuid.uuid4().hex}", email.upper())
    me = (await client.get("/api/me")).json()
    assert [o["id"] for o in me["organizations"]] == [org["id"]]


async def test_unverified_email_never_takes_over_an_account(client, idp, relink):
    email = f"take-{uuid.uuid4().hex[:6]}@example.com"
    await sign_in(client, idp, f"user_a_{uuid.uuid4().hex}", email)
    await client.post("/api/organizations", json={"name": "Private"})
    await client.get("/auth/logout")

    await sign_in(client, idp, f"user_b_{uuid.uuid4().hex}", email, verified=False)
    me = (await client.get("/api/me")).json()
    assert me["organizations"] == []


def test_public_pages_served_on_the_marketing_domain():
    from getmatics.app_service.main import is_site_page

    for path in ("/", "/docs/", "/docs", "/privacy/", "/terms/", "/support/", "/_next/x.js"):
        assert is_site_page(path), path
    assert not is_site_page("/app/")
