"""Portal sign-in: /auth/login, /auth/callback, /auth/logout."""

from __future__ import annotations

import logging
import secrets
import uuid
from html import escape
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select

from getmatics.auth import tokens
from getmatics.auth.workos import AuthError, IdentityProvider
from getmatics.config import get_settings
from getmatics.db import identity_session
from getmatics.tenancy.models import User
from getmatics.tenancy.service import upsert_user

log = logging.getLogger(__name__)

SESSION_COOKIE = "gm_session"
STATE_COOKIE = "gm_oauth_state"
STATE_MAX_AGE = 600
RETRY_COOKIE = "gm_login_retry"
REFERRAL_COOKIE = "gm_ref"  # who invited this visitor, see billing/credits.py

router = APIRouter(prefix="/auth", tags=["auth"])


def get_identity_provider(request: Request) -> IdentityProvider:
    return request.app.state.identity_provider


def _set_cookie(response: RedirectResponse, name: str, value: str, max_age: int) -> None:
    response.set_cookie(
        name,
        value,
        max_age=max_age,
        httponly=True,
        secure=get_settings().secure_cookies,
        samesite="lax",
        path="/",
    )


def safe_next(value: str | None) -> str | None:
    """A same-site path to return to after sign-in, or None (no open redirects)."""
    if not value or not value.startswith("/") or value.startswith("//") or "\\" in value:
        return None
    if not value.startswith(("/app/", "/oauth/authorize")) or len(value) > 4000:
        return None
    return value


@router.get("/login")
async def login(
    idp: Annotated[IdentityProvider, Depends(get_identity_provider)], next: str | None = None
):
    nonce = secrets.token_urlsafe(24)
    response = RedirectResponse(idp.authorization_url(state=nonce), status_code=302)
    state: dict[str, str] = {"n": nonce}
    if target := safe_next(next):
        state["next"] = target
    _set_cookie(response, STATE_COOKIE, tokens.sign(state, STATE_MAX_AGE, "state"), STATE_MAX_AGE)
    return response


def _sign_in_problem(message: str, status: int = 400) -> HTMLResponse:
    home = get_settings().app_base_url.rstrip("/")
    response = HTMLResponse(
        f"""<!doctype html><meta charset="utf-8"><title>Sign-in problem</title>
<body style="font-family:system-ui,sans-serif;max-width:560px;margin:60px auto;padding:0 20px">
<h1 style="font-size:22px">Sign-in did not complete</h1><p>{escape(message)}</p>
<p>Open <a href="{escape(home)}/auth/login">{escape(home)}</a> in this browser to try
again. Use exactly this address (not 127.0.0.1 or another port), because the
sign-in cookie only works on the address the app is configured with.</p></body>""",
        status_code=status,
    )
    response.delete_cookie(RETRY_COOKIE, path="/auth")
    return response


def _state_problem(cookie: str | None, stored: dict | None, state: str | None) -> str | None:
    """Why the returning sign-in does not match the one we started (None if it does)."""
    if not state:
        return "The address WorkOS sent you back to had no state value."
    if not cookie:
        return (
            "No sign-in cookie reached the app. The browser may block cookies for this "
            "address, or sign-in was started from another address or from the WorkOS page."
        )
    if stored is None:
        return (
            "The sign-in cookie expired (over 10 minutes) or was signed with a different "
            "SESSION_SECRET (for example, the app restarted with SESSION_SECRET empty)."
        )
    if not secrets.compare_digest(stored["n"], state):
        return "The sign-in cookie belongs to another sign-in attempt (two tabs, or Back)."
    return None


@router.get("/callback")
async def callback(
    request: Request,
    idp: Annotated[IdentityProvider, Depends(get_identity_provider)],
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    gm_oauth_state: Annotated[str | None, Cookie()] = None,
    gm_login_retry: Annotated[str | None, Cookie()] = None,
    gm_ref: Annotated[str | None, Cookie()] = None,
):
    if error:
        return _sign_in_problem("Sign-in was cancelled or failed.")
    # Some copy-paste paths turn "&state=" into "&amp;state="; accept that too.
    state = state or request.query_params.get("amp;state")
    stored = tokens.verify(gm_oauth_state, "state")
    problem = _state_problem(gm_oauth_state, stored, state)
    if not code or problem:
        # Usually harmless: the login page sat open for over 10 minutes, the browser
        # went back to an old callback, or sign-in started from the WorkOS page
        # itself. Start a fresh sign-in once; WorkOS usually completes it silently.
        log.warning("sign-in state mismatch", extra={"reason": problem or "no code"})
        if gm_login_retry:
            return _sign_in_problem(problem or "WorkOS returned no sign-in code.")
        response = RedirectResponse("/auth/login", status_code=302)
        response.set_cookie(
            RETRY_COOKIE,
            "1",
            max_age=120,
            httponly=True,
            secure=get_settings().secure_cookies,
            samesite="lax",
            path="/auth",
        )
        return response
    try:
        result = await idp.authenticate(code)
    except AuthError as exc:
        log.warning("sign-in failed: %s", exc)
        raise HTTPException(401, "Sign-in failed. Please try again.") from exc

    async with identity_session() as session:
        known = await session.scalar(
            select(User.id).where(User.workos_user_id == result.profile.workos_user_id)
        )
        user = await upsert_user(session, result.profile)
        user_id = user.id
    if gm_ref and known is None:
        from getmatics.billing import credits

        await credits.joined(user_id, gm_ref)

    settings = get_settings()
    payload = {"uid": str(user_id)}
    if result.workos_session_id:
        payload["sid"] = result.workos_session_id
    response = RedirectResponse(safe_next(stored.get("next")) or "/app/", status_code=302)
    _set_cookie(
        response,
        SESSION_COOKIE,
        tokens.sign(payload, settings.session_max_age_seconds, "session"),
        settings.session_max_age_seconds,
    )
    response.delete_cookie(STATE_COOKIE, path="/")
    response.delete_cookie(RETRY_COOKIE, path="/auth")
    response.delete_cookie(REFERRAL_COOKIE, path="/")
    log.info("user signed in", extra={"user_id": str(user_id)})
    return response


@router.get("/logout")
async def logout(
    idp: Annotated[IdentityProvider, Depends(get_identity_provider)],
    gm_session: Annotated[str | None, Cookie()] = None,
):
    payload = tokens.verify(gm_session, "session")
    home = get_settings().app_base_url.rstrip("/") + "/"
    target = home
    if payload and payload.get("sid"):
        target = idp.logout_url(payload["sid"], return_to=home)
    response = RedirectResponse(target, status_code=302)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


def session_user_id(gm_session: str | None) -> uuid.UUID | None:
    payload = tokens.verify(gm_session, "session")
    try:
        return uuid.UUID(payload["uid"]) if payload else None
    except (KeyError, ValueError):
        return None


def current_user_id(gm_session: Annotated[str | None, Cookie()] = None) -> uuid.UUID:
    """FastAPI dependency: the signed-in user's id, or 401."""
    payload = tokens.verify(gm_session, "session")
    if not payload:
        raise HTTPException(401, "Not signed in")
    try:
        return uuid.UUID(payload["uid"])
    except (KeyError, ValueError) as exc:
        raise HTTPException(401, "Not signed in") from exc
