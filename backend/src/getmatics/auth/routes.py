"""Portal sign-in. The pages are the portal's own (/login/, /signup/, ...); they post to
/auth/password (password.py). Here: entry points, Google, the callback and sign-out."""

from __future__ import annotations

import logging
import secrets
import uuid
from html import escape
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select

from getmatics.auth import tokens
from getmatics.auth.workos import (
    GOOGLE,
    HOSTED,
    AuthError,
    AuthRefused,
    AuthResult,
    IdentityProvider,
)
from getmatics.config import get_settings
from getmatics.db import identity_session
from getmatics.tenancy.models import User
from getmatics.tenancy.service import upsert_user

log = logging.getLogger(__name__)

SESSION_COOKIE = "gm_session"
STATE_COOKIE = "gm_oauth_state"
STATE_MAX_AGE = 600
RETRY_COOKIE = "gm_login_retry"
VERIFY_COOKIE = "gm_verify"  # an email verification that is waiting for its code
VERIFY_MAX_AGE = 1800
REFERRAL_COOKIE = "gm_ref"  # who invited this visitor, see billing/credits.py

router = APIRouter(prefix="/auth", tags=["auth"])


def get_identity_provider(request: Request) -> IdentityProvider:
    return request.app.state.identity_provider


def _set_cookie(response: Response, name: str, value: str, max_age: int, path: str = "/") -> None:
    response.set_cookie(
        name,
        value,
        max_age=max_age,
        httponly=True,
        secure=get_settings().secure_cookies,
        samesite="lax",
        path=path,
    )


def safe_next(value: str | None) -> str | None:
    """A same-site path to return to after sign-in, or None (no open redirects)."""
    if not value or not value.startswith("/") or value.startswith("//") or "\\" in value:
        return None
    if not value.startswith(("/app/", "/oauth/authorize")) or len(value) > 4000:
        return None
    return value


def page(path: str, **query: str | None) -> str:
    """A sign-in page's address, with the query values that are set."""
    values = {k: v for k, v in query.items() if v}
    return f"{path}?{urlencode(values)}" if values else path


def _start(idp: IdentityProvider, provider: str, next: str | None) -> RedirectResponse:
    nonce = secrets.token_urlsafe(24)
    response = RedirectResponse(idp.authorization_url(nonce, provider), status_code=302)
    state: dict[str, str] = {"n": nonce}
    if target := safe_next(next):
        state["next"] = target
    _set_cookie(response, STATE_COOKIE, tokens.sign(state, STATE_MAX_AGE, "state"), STATE_MAX_AGE)
    return response


@router.get("/login")
async def login(next: str | None = None):
    """Every "please sign in" redirect in the app comes here."""
    return RedirectResponse(page("/login/", next=safe_next(next)), status_code=302)


@router.get("/continue")
async def go_on(next: str | None = None):
    """Where the sign-in page sends someone who is already signed in."""
    return RedirectResponse(safe_next(next) or "/app/", status_code=302)


@router.get("/google")
async def google(
    idp: Annotated[IdentityProvider, Depends(get_identity_provider)], next: str | None = None
):
    return _start(idp, GOOGLE, next)


@router.get("/hosted")
async def hosted(
    idp: Annotated[IdentityProvider, Depends(get_identity_provider)], next: str | None = None
):
    """WorkOS's own page: only for steps our pages do not have (two-factor codes,
    company single sign-on), and to finish a sign-in that started there."""
    return _start(idp, HOSTED, next)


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
        problem = "cancelled" if error == "access_denied" else "failed"
        return RedirectResponse(page("/login/", error=problem), status_code=302)
    # Some copy-paste paths turn "&state=" into "&amp;state="; accept that too.
    state = state or request.query_params.get("amp;state")
    stored = tokens.verify(gm_oauth_state, "state")
    problem = _state_problem(gm_oauth_state, stored, state)
    if not code or problem:
        # Usually harmless: Google's page sat open for over 10 minutes or the browser
        # went back to an old callback. Ask to sign in again. Without a state value the
        # sign-in started on WorkOS's own page (its invitation emails link there):
        # start again through that page, which then usually completes silently.
        log.warning("sign-in state mismatch", extra={"reason": problem or "no code"})
        if gm_login_retry:
            return _sign_in_problem(problem or "WorkOS returned no sign-in code.")
        again = page("/login/", error="expired") if state else "/auth/hosted"
        response = RedirectResponse(again, status_code=302)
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
    target = safe_next(stored.get("next"))
    try:
        result = await idp.authenticate(code)
    except AuthRefused as exc:
        if exc.code == "email_verification_required":
            response = RedirectResponse(page("/verify-email/", next=target), status_code=302)
            wait_for_code(response, exc)
        else:
            log.warning("sign-in failed: %s", exc)
            response = RedirectResponse(page("/login/", error="failed", next=target), 302)
        response.delete_cookie(STATE_COOKIE, path="/")
        return response
    except AuthError as exc:
        log.warning("sign-in failed: %s", exc)
        return RedirectResponse(page("/login/", error="failed", next=target), status_code=302)

    response = RedirectResponse(target or "/app/", status_code=302)
    await complete(response, result, gm_ref)
    return response


def wait_for_code(response: Response, step: AuthRefused) -> None:
    """Remember, in this browser only, which sign-in the emailed code will finish."""
    waiting = {
        "pt": step.data.get("pending_authentication_token"),
        "ev": step.data.get("email_verification_id"),
        "em": step.data.get("email"),
    }
    value = tokens.sign(waiting, VERIFY_MAX_AGE, "verify")
    _set_cookie(response, VERIFY_COOKIE, value, VERIFY_MAX_AGE, path="/auth")


async def complete(response: Response, result: AuthResult, referral: str | None) -> None:
    """Store the person and sign this browser in, however they proved who they are."""
    async with identity_session() as session:
        known = await session.scalar(
            select(User.id).where(User.workos_user_id == result.profile.workos_user_id)
        )
        user = await upsert_user(session, result.profile)
        user_id = user.id
    if referral and known is None:
        from getmatics.billing import credits

        await credits.joined(user_id, referral)

    settings = get_settings()
    payload = {"uid": str(user_id)}
    if result.workos_session_id:
        payload["sid"] = result.workos_session_id
    _set_cookie(
        response,
        SESSION_COOKIE,
        tokens.sign(payload, settings.session_max_age_seconds, "session"),
        settings.session_max_age_seconds,
    )
    response.delete_cookie(STATE_COOKIE, path="/")
    response.delete_cookie(RETRY_COOKIE, path="/auth")
    response.delete_cookie(VERIFY_COOKIE, path="/auth")
    response.delete_cookie(REFERRAL_COOKIE, path="/")
    log.info("user signed in", extra={"user_id": str(user_id)})


@router.get("/logout")
async def logout(
    idp: Annotated[IdentityProvider, Depends(get_identity_provider)],
    gm_session: Annotated[str | None, Cookie()] = None,
):
    payload = tokens.verify(gm_session, "session")
    if payload and payload.get("sid"):
        try:
            await idp.end_session(payload["sid"])
        except AuthError as exc:  # already ended, or WorkOS is down: sign out here anyway
            log.info("WorkOS session not ended: %s", exc)
    response = RedirectResponse("/", status_code=302)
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
