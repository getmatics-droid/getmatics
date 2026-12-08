import pytest
from pydantic import ValidationError

from getmatics.config import Settings


def test_neon_url_gets_psycopg_driver():
    s = Settings(database_url="postgresql://u:p@host/db?sslmode=require")
    assert s.database_url.get_secret_value().startswith("postgresql+psycopg://")


def test_production_requires_secrets():
    with pytest.raises(ValidationError):
        Settings(
            environment="production", workos_client_id="", workos_api_key="", session_secret=""
        )


def test_production_rejects_short_session_secret():
    with pytest.raises(ValidationError):
        Settings(
            environment="production",
            workos_client_id="client_x",
            workos_api_key="sk_x",
            session_secret="short",
        )
