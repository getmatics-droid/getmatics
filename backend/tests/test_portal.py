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
