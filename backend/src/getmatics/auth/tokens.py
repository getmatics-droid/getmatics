"""Small signed tokens for cookies (session and OAuth state).

Format: base64url(json payload) + "." + base64url(HMAC-SHA256). The payload is
readable, so it holds ids only, never secrets.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
from functools import lru_cache
from typing import Any

from getmatics.config import Environment, get_settings

log = logging.getLogger(__name__)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


@lru_cache
def _secret() -> bytes:
    settings = get_settings()
    value = settings.session_secret.get_secret_value()
    if not value:
        if settings.environment not in (Environment.DEV, Environment.TEST):
            raise RuntimeError("SESSION_SECRET is not set")
        log.warning("SESSION_SECRET is not set; using a random one (sessions end on restart)")
        value = secrets.token_urlsafe(48)
    return value.encode()


def sign(payload: dict[str, Any], max_age_seconds: int, purpose: str) -> str:
    body = dict(payload, exp=int(time.time()) + max_age_seconds, pur=purpose)
    raw = _b64(json.dumps(body, separators=(",", ":"), sort_keys=True).encode())
    mac = hmac.new(_secret(), raw.encode(), hashlib.sha256).digest()
    return f"{raw}.{_b64(mac)}"


def verify(token: str | None, purpose: str) -> dict[str, Any] | None:
    """Return the payload if the token is genuine, unexpired and for this purpose."""
    if not token or token.count(".") != 1:
        return None
    raw, mac = token.split(".")
    expected = hmac.new(_secret(), raw.encode(), hashlib.sha256).digest()
    try:
        if not hmac.compare_digest(_unb64(mac), expected):
            return None
        payload = json.loads(_unb64(raw))
    except (ValueError, TypeError):
        return None
    if payload.get("pur") != purpose or int(payload.get("exp", 0)) < time.time():
        return None
    return payload
