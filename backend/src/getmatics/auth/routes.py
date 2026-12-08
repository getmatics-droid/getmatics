"""Portal sign-in: /auth/login, /auth/callback, /auth/logout."""

from __future__ import annotations

import logging
import secrets
import uuid
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse

from getmatics.auth import tokens
from getmatics.auth.workos import AuthError, IdentityProvider
from getmatics.config import get_settings
from getmatics.db import identity_session
from getmatics.tenancy.service import upsert_user

log = logging.getLogger(__name__)

SESSION_COOKIE = "gm_session"
STATE_COOKIE = "gm_oauth_state"
STATE_MAX_AGE = 600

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


@router.get("/login")
async def login(idp: Annotated[IdentityProvider, Depends(get_identity_provider)]):
    nonce = secrets.token_urlsafe(24)
    response = RedirectResponse(idp.authorization_url(state=nonce), status_code=302)
    _set_cookie(
        response, STATE_COOKIE, tokens.sign({"n": nonce}, STATE_MAX_AGE, "state"), STATE_MAX_AGE
    )
    return response


@router.get("/callback")
async def callback(
    idp: Annotated[IdentityProvider, Depends(get_identity_provider)],
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    gm_oauth_state: Annotated[str | None, Cookie()] = None,
):
    if error:
        raise HTTPException(400, "Sign-in was cancelled or failed. Please try again.")
    stored = tokens.verify(gm_oauth_state, "state")
    if not code or not state or not stored or not secrets.compare_digest(stored["n"], state):
        raise HTTPException(400, "Sign-in link expired or invalid. Please try again.")
    try:
        result = await idp.authenticate(code)
    except AuthError as exc:
        log.warning("sign-in failed: %s", exc)
        raise HTTPException(401, "Sign-in failed. Please try again.") from exc

    async with identity_session() as session:
        user = await upsert_user(session, result.profile)
        user_id = user.id

    settings = get_settings()
    payload = {"uid": str(user_id)}
    if result.workos_session_id:
        payload["sid"] = result.workos_session_id
    response = RedirectResponse("/app/", status_code=302)
    _set_cookie(
        response,
        SESSION_COOKIE,
        tokens.sign(payload, settings.session_max_age_seconds, "session"),
        settings.session_max_age_seconds,
    )
    response.delete_cookie(STATE_COOKIE, path="/")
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


def current_user_id(gm_session: Annotated[str | None, Cookie()] = None) -> uuid.UUID:
    """FastAPI dependency: the signed-in user's id, or 401."""
    payload = tokens.verify(gm_session, "session")
    if not payload:
        raise HTTPException(401, "Not signed in")
    try:
        return uuid.UUID(payload["uid"])
    except (KeyError, ValueError) as exc:
        raise HTTPException(401, "Not signed in") from exc
