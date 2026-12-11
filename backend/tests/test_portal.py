"""The app service serves the built portal at "/", or a clear placeholder when it is missing."""

import httpx

from getmatics.app_service.main import create_app
from getmatics.config import Settings, get_settings


async def _get(app, path):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as c:
        return await c.get(path)


async def test_serves_portal_when_built(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<h1>portal home</h1>")
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "index.html").write_text("<h1>dashboard</h1>")
    monkeypatch.setenv("PORTAL_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        app = create_app()
        assert "portal home" in (await _get(app, "/")).text
        assert "dashboard" in (await _get(app, "/app/")).text
        assert (await _get(app, "/healthz")).status_code == 200
    finally:
        get_settings.cache_clear()


async def test_placeholder_when_portal_missing():
    r = await _get(create_app(), "/")
    assert r.status_code == 503 and "npm run build" in r.text


def test_relative_portal_dir_is_taken_from_backend_folder():
    path = Settings(portal_dir="../frontend/out").portal_path
    assert path.is_absolute() and path.parts[-2:] == ("frontend", "out")
    assert (path.parent.parent / "backend" / "pyproject.toml").is_file()


async def test_marketing_domain_serves_public_pages_only(tmp_path, monkeypatch):
    """SITE_BASE_URL: home, privacy, terms and support answer on the marketing
    domain; the app itself and sign-in move to APP_BASE_URL."""
    for page in ("", "privacy", "terms", "support", "app"):
        (tmp_path / page).mkdir(exist_ok=True)
        (tmp_path / page / "index.html").write_text(f"<h1>{page or 'home'}</h1>")
    (tmp_path / "_next").mkdir()
    (tmp_path / "_next" / "a.js").write_text("js")
    monkeypatch.setenv("PORTAL_DIR", str(tmp_path))
    monkeypatch.setenv("SITE_BASE_URL", "https://site.example")
    get_settings.cache_clear()
    try:
        app = create_app()
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://site.example"
        ) as c:
            assert "home" in (await c.get("/")).text
            for page in ("privacy", "terms", "support"):
                assert page in (await c.get(f"/{page}/")).text
            assert (await c.get("/_next/a.js")).status_code == 200
            r = await c.get("/terms")  # trailing slash added by the portal, same host
            assert r.status_code in (200, 307) and "testserver" not in r.headers.get("location", "")
            for path in ("/app/", "/auth/login", "/oauth/authorize"):
                r = await c.get(path)
                assert r.status_code == 307
                assert r.headers["location"] == f"http://testserver{path}"
            assert (await c.get("/api/me")).status_code == 401
    finally:
        get_settings.cache_clear()


async def test_production_hides_api_docs(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("WORKOS_CLIENT_ID", "client_x")
    monkeypatch.setenv("WORKOS_API_KEY", "sk_x")
    get_settings.cache_clear()
    try:
        app = create_app()
        assert (await _get(app, "/api/docs")).status_code == 404
        assert (await _get(app, "/openapi.json")).status_code == 404
    finally:
        get_settings.cache_clear()


async def test_development_shows_api_docs():
    assert (await _get(create_app(), "/api/docs")).status_code == 200
