"""ChatGPT plugin directory: domain verification token on both services."""

from __future__ import annotations

import httpx
import pytest
from test_api import FakeIdP

from getmatics.app_service.main import create_app
from getmatics.config import get_settings
from getmatics.mcp_service.main import create_app as create_mcp_app

PATH = "/.well-known/openai-apps-challenge"


@pytest.fixture
def token(monkeypatch):
    def set_token(value: str | None):
        if value is None:
            monkeypatch.delenv("OPENAI_APPS_CHALLENGE", raising=False)
        else:
            monkeypatch.setenv("OPENAI_APPS_CHALLENGE", value)
        get_settings.cache_clear()

    yield set_token
    get_settings.cache_clear()


async def _get(app, base: str) -> httpx.Response:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=base) as c:
        return await c.get(PATH)


@pytest.mark.parametrize("service", ["app", "mcp"])
async def test_challenge(token, service):
    def build():
        if service == "app":
            return create_app(identity_provider=FakeIdP()), "http://testserver"
        return create_mcp_app(), get_settings().mcp_base_url

    token(None)
    r = await _get(*build())
    assert r.status_code == 404

    token("  abc123-token \n")
    r = await _get(*build())
    assert r.status_code == 200
    assert r.text == "abc123-token"
    assert r.headers["content-type"].startswith("text/plain")
