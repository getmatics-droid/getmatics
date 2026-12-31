"""Our own sign-in pages' endpoints, against a small WorkOS stand-in that answers with the
shapes in WorkOS's API reference (and in its official emulator, @workos/emulate)."""

import json
import uuid
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from getmatics.app_service.main import create_app
from getmatics.auth import tokens
from getmatics.auth.workos import WorkOSAuthKit
from getmatics.config import get_settings

pytestmark = pytest.mark.usefixtures("database")

NEXT = "/oauth/authorize?client_id=gmc_1&state=abc"
GOOD = "correct horse battery"


class FakeWorkOS:
    """Users by email; the emailed code is always 123456 and the reset token "tok"."""

    def __init__(self):
        self.users: dict[str, dict] = {}
        self.mails: list[tuple[str, str]] = []
        self.bodies: list[dict] = []
        self.answer: httpx.Response | None = None  # forced answer for authenticate

    def add(self, email, password=GOOD, verified=True):
        self.users[email] = {
            "id": f"user_{uuid.uuid4().hex}",
            "email": email,
            "password": password,
            "email_verified": verified,
        }
        return self.users[email]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/user_management")
        body = json.loads(request.content) if request.content else {}
        self.bodies.append(body)
        if path == "/authenticate":
            return self.answer or self.authenticate(body)
        assert request.headers["authorization"].startswith("Bearer ")
        if path == "/users":
            if body["email"] in self.users:
                return self.refuse("user_creation_error", {"code": "email_not_available"})
            if len(body["password"]) < 10:
                short = {"code": "password_too_short", "minimum_length": 10}
                return self.refuse("password_strength_error", short)
            user = self.add(body["email"], body["password"], verified=False)
            user["first_name"], user["last_name"] = body.get("first_name"), body.get("last_name")
            return httpx.Response(201, json={"id": user["id"]})
        if path.startswith("/email_verification/"):
            return httpx.Response(200, json={"user_id": path.split("_")[-1], "code": "123456"})
        if path.endswith("/email_verification/send"):
            self.mails.append(("code", path))
            return httpx.Response(200, json={"user": {}})
        if path == "/password_reset":
            if body["email"] not in self.users:
                return httpx.Response(404, json={"code": "entity_not_found"})
            self.mails.append(("reset", body["email"]))
            return httpx.Response(201, json={"password_reset_token": "tok"})
        if path == "/password_reset/confirm":
            if body["token"] != "tok":
                return httpx.Response(404, json={"code": "password_reset_token_not_found"})
            user = next(iter(self.users.values()))
            user.update(password=body["new_password"], email_verified=True)
            return httpx.Response(200, json={"user": user})
        raise AssertionError(path)

    @staticmethod
    def refuse(code, *errors, status=400):
        return httpx.Response(status, json={"code": code, "message": "m", "errors": errors})

    def authenticate(self, body):
        if body["grant_type"] == "password":
            user = self.users.get(body["email"])
            if not user or user["password"] != body["password"]:
                return self.refuse("invalid_credentials")
        elif body["grant_type"] == "authorization_code":
            user = self.users[body["code"]]
        else:
            if body["code"] != "123456":
                return self.refuse("invalid_one_time_code")
            user = next(u for u in self.users.values() if u["id"] == body[PENDING])
            user["email_verified"] = True
        if not user["email_verified"]:
            self.mails.append(("code", user["email"]))
            step = {
                "code": "email_verification_required",
                PENDING: user["id"],
                "email_verification_id": f"email_verification_{user['id']}",
                "email": user["email"],
            }
            return httpx.Response(403, json=step)
        return httpx.Response(200, json={"user": user, "access_token": None})


PENDING = "pending_authentication_token"


@pytest.fixture
def workos():
    return FakeWorkOS()


@pytest.fixture
async def client(workos):
    http = httpx.AsyncClient(transport=httpx.MockTransport(workos))
    app = create_app(identity_provider=WorkOSAuthKit(get_settings(), http=http))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as c:
        yield c


def address() -> str:
    return f"p-{uuid.uuid4().hex[:8]}@example.com"


async def post(client, step, **body):
    return await client.post(f"/auth/password/{step}", json=body)


async def signed_in(client) -> str | None:
    r = await client.get("/api/me")
    return r.json()["email"] if r.status_code == 200 else None


async def test_sign_up_verify_and_arrive(client, workos):
    email = address()
    r = await post(
        client, "signup", name="Maya  van Dijk", email=f" {email.upper()} ", password=GOOD
    )
    assert r.json() == {"verify": True} and await signed_in(client) is None
    assert (await client.get("/auth/password/verify")).json() == {"email": email}
    assert (workos.users[email]["first_name"], workos.users[email]["last_name"]) == (
        "Maya",
        "van Dijk",
    )

    r = await post(client, "verify", code="000000")
    assert r.status_code == 400 and "not right" in r.json()["detail"]
    r = await post(client, "resend")
    assert r.json() == {"sent": True} and len(workos.mails) == 2
    r = await post(client, "verify", code="123 456", next=NEXT)
    assert r.json() == {"redirect": NEXT}
    assert await signed_in(client) == email
    assert (await client.get("/auth/password/verify")).json() == {"email": None}


async def test_sign_in_returns_to_where_they_were_going(client, workos):
    email = address()
    workos.add(email)
    r = await client.get("/auth/login", params={"next": NEXT})
    assert parse_qs(urlparse(r.headers["location"]).query)["next"] == [NEXT]
    r = await post(client, "login", email=email, password="wrong")
    assert r.status_code == 400 and r.json()["code"] == "wrong"
    assert await signed_in(client) is None
    r = await post(client, "login", email=email, password=GOOD, next=NEXT)
    assert r.json() == {"redirect": NEXT} and await signed_in(client) == email
    assert workos.bodies[-1]["ip_address"] == "127.0.0.1"


async def test_never_redirects_to_another_site(client, workos):
    email = address()
    workos.add(email)
    for bad in ("https://evil.example/", "//evil.example/app/", "/\\evil.example"):
        r = await post(client, "login", email=email, password=GOOD, next=bad)
        assert r.json() == {"redirect": "/app/"}
        assert (await client.get("/auth/continue", params={"next": bad})).headers[
            "location"
        ] == "/app/"
        assert (await client.get("/auth/login", params={"next": bad})).headers[
            "location"
        ] == "/login/"


async def test_another_website_cannot_sign_someone_in(client, workos):
    email = address()
    workos.add(email)
    body = {"email": email, "password": GOOD}
    for site in ("cross-site", "same-site"):
        r = await client.post("/auth/password/login", json=body, headers={"Sec-Fetch-Site": site})
        assert r.status_code == 403
    r = await client.post(
        "/auth/password/login", content=json.dumps(body), headers={"Content-Type": "text/plain"}
    )
    assert r.status_code == 403 and await signed_in(client) is None


async def test_sign_up_problems_are_explained(client, workos):
    r = await post(client, "signup", email=address(), password="short")
    assert r.status_code == 400 and r.json()["detail"] == "Use at least 10 characters."
    r = await post(client, "signup", email="not-an-email", password=GOOD)
    assert r.status_code == 400 and "valid email" in r.json()["detail"]
    email = address()
    workos.add(email, "a different password")
    r = await post(client, "signup", email=email, password=GOOD)
    assert r.status_code == 400 and r.json()["code"] == "exists"
    # Left before entering the code: signing up again just sends a new one.
    email = address()
    workos.add(email, verified=False)
    assert (await post(client, "signup", email=email, password=GOOD)).json() == {"verify": True}


async def test_wrong_passwords_are_limited_per_account(client, workos):
    email = address()
    workos.add(email)
    limits = client._transport.app.state.sign_in_limits
    for _ in range(10):
        limits.failed(email, "127.0.0.1")
    r = await post(client, "login", email=email, password=GOOD)
    assert r.status_code == 429 and "Too many attempts" in r.json()["detail"]
    other = address()
    workos.add(other)
    assert (await post(client, "login", email=other, password=GOOD)).status_code == 200


async def test_reset_password_signs_in_and_continues(client, workos):
    email = address()
    # Never says whether the account exists.
    r = await post(client, "forgot", email=email, next=NEXT)
    assert r.json() == {"sent": True} and workos.mails == []
    workos.add(email, "forgotten password")
    for _ in range(6):
        assert (await post(client, "forgot", email=email, next=NEXT)).json() == {"sent": True}
    assert workos.mails == [("reset", email)] * 3  # four tries in 15 minutes, one unknown

    r = await post(client, "reset", token="old", password=GOOD)
    assert r.status_code == 410 and r.json()["code"] == "expired"
    r = await post(client, "reset", token="tok", password=GOOD)
    assert r.json() == {"redirect": NEXT} and await signed_in(client) == email


async def test_steps_we_do_not_have_go_to_workos(client, workos):
    workos.answer = FakeWorkOS.refuse("mfa_challenge", status=403)
    r = await post(client, "login", email=address(), password=GOOD, next=NEXT)
    target = r.json()["redirect"]
    assert target.startswith("/auth/hosted?next=")
    r = await client.get(target)
    assert parse_qs(urlparse(r.headers["location"]).query)["provider"] == ["authkit"]
    # OAuth-style errors name themselves in "error" instead of "code".
    workos.answer = httpx.Response(403, json={"error": "sso_required"})
    r = await post(client, "login", email=address(), password=GOOD)
    assert r.json() == {"redirect": "/auth/hosted"}


async def test_workos_down_is_not_a_wrong_password(client, workos):
    workos.answer = httpx.Response(503)
    r = await post(client, "login", email=address(), password=GOOD)
    assert r.status_code == 502 and "not available" in r.json()["detail"]


async def test_google_sign_in_that_still_needs_a_code(client, workos):
    email = address()
    workos.add(email, verified=False)
    r = await client.get("/auth/google", params={"next": NEXT})
    query = parse_qs(urlparse(r.headers["location"]).query)
    assert query["provider"] == ["GoogleOAuth"]
    r = await client.get("/auth/callback", params={"code": email, "state": query["state"][0]})
    assert r.headers["location"].startswith("/verify-email/?next=")
    r = await post(client, "verify", code="123456", next=NEXT)
    assert r.json() == {"redirect": NEXT} and await signed_in(client) == email


async def test_cancelled_google_and_invitation_from_workos(client):
    r = await client.get("/auth/callback", params={"error": "access_denied"})
    assert r.headers["location"] == "/login/?error=cancelled"
    # WorkOS's invitation email leads to its own page, which returns without a state.
    r = await client.get("/auth/callback", params={"code": "c"})
    assert r.headers["location"] == "/auth/hosted"


async def test_verification_needs_the_browser_that_started_it(client):
    assert (await post(client, "verify", code="123456")).status_code == 410
    assert (await post(client, "resend")).status_code == 410
    # A session cookie is no stand-in: every token is for one purpose.
    client.cookies.set("gm_verify", tokens.sign({"pt": "x"}, 60, "session"))
    assert (await post(client, "verify", code="123456")).status_code == 410
