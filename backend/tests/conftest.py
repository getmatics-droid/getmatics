"""Test setup. Database tests need TEST_DATABASE_URL pointing at a throwaway database
owned by a NON-superuser role (superusers skip Row Level Security, so the
isolation tests would prove nothing)."""

from __future__ import annotations

import os

os.environ["ENVIRONMENT"] = "test"
os.environ["SESSION_SECRET"] = "test-secret-" + "x" * 40
os.environ["APP_BASE_URL"] = "http://testserver"
os.environ["PORTAL_DIR"] = "/nonexistent"
os.environ["GOOGLE_OAUTH_CLIENT_ID"] = "test-client.apps.googleusercontent.com"
os.environ["GOOGLE_OAUTH_CLIENT_SECRET"] = "test-google-secret"
os.environ["GOOGLE_WEB_ACCESS"] = "all"
os.environ["META_APP_ID"] = "1234567890"
os.environ["META_APP_SECRET"] = "test-meta-secret"
os.environ["META_CONFIG_ID"] = "555"
# A fixed, test-only Fernet key (not used anywhere real).
os.environ["CREDENTIALS_ENCRYPTION_KEY"] = "dGVzdC1vbmx5LWtleS1ub3QtYS1zZWNyZXQtMDAwMDA="
if os.environ.get("TEST_DATABASE_URL"):
    # Parallel runs (pytest -n 2): each worker has its own database, ..._gw0, ..._gw1.
    if worker := os.environ.get("PYTEST_XDIST_WORKER"):
        os.environ["TEST_DATABASE_URL"] += f"_{worker}"
    os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]

import pytest  # noqa: E402

needs_db = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL is not set"
)


@pytest.fixture(scope="session")
async def database():
    if not os.environ.get("TEST_DATABASE_URL"):
        pytest.skip("TEST_DATABASE_URL is not set")
    from pathlib import Path

    from alembic.config import Config
    from sqlalchemy import text

    from alembic import command
    from getmatics.db import get_engine
    from getmatics.seed import seed

    cfg = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")

    async with get_engine().connect() as conn:
        is_super = (
            await conn.execute(
                text("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user")
            )
        ).scalar()
    assert not is_super, "Tests must connect as a role that does not bypass RLS"

    await seed()
    yield
    await get_engine().dispose()
