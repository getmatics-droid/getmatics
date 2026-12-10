"""Google Ads connection endpoints.

Browser redirects (not JSON):
  GET /integrations/google-ads/connect?workspace_id=...   start Google OAuth
  GET /integrations/google-ads/callback                    Google returns here

Portal API (JSON):
  GET    /api/workspaces/{id}/google-ads            connection state and accounts
  POST   /api/workspaces/{id}/google-ads/refresh    re-read the account list
  PUT    /api/workspaces/{id}/google-ads/accounts   choose accounts and history
  DELETE /api/workspaces/{id}/google-ads            disconnect (revokes at Google)
"""

from __future__ import annotations

import logging
import secrets
import uuid
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from getmatics import audit
from getmatics.auth import tokens
from getmatics.auth.routes import current_user_id
from getmatics.config import get_settings
from getmatics.db import tenant_session
from getmatics.integrations import crypto, service
from getmatics.integrations.google_ads.gateway import (
    ADWORDS_SCOPE,
    GoogleAdsGateway,
    GoogleError,
)
from getmatics.integrations.models import (
    DEFAULT_HISTORY_MONTHS,
    MAX_DAILY_HISTORY_MONTHS,
    MAX_HISTORY_MONTHS,
    AdAccount,
    Integration,
)
from getmatics.sync import planner
from getmatics.tenancy import permissions

log = logging.getLogger(__name__)

STATE_COOKIE = "gm_google_ads_state"
STATE_MAX_AGE = 600

UserId = Annotated[uuid.UUID, Depends(current_user_id)]

oauth_router = APIRouter(prefix="/integrations/google-ads", tags=["google-ads"])
api_router = APIRouter(prefix="/api/workspaces/{workspace_id}/google-ads", tags=["google-ads"])


def get_gateway(request: Request) -> GoogleAdsGateway:
    return request.app.state.google_ads


Gateway = Annotated[GoogleAdsGateway, Depends(get_gateway)]


def _workspace_page(workspace_id: uuid.UUID | str, **params: str) -> str:
    return "/app/workspace/?" + urlencode({"id": str(workspace_id), **params})


def _require_configured() -> None:
    missing = get_settings().google_ads_missing_settings
    if missing:
        raise HTTPException(
            503,
            f"Google Ads is not configured on this server. Missing: {', '.join(missing)}.",
        )


# --- OAuth redirects -------------------------------------------------------


@oauth_router.get("/connect")
async def connect(workspace_id: uuid.UUID, user_id: UserId, gateway: Gateway):
    _require_configured()
    try:
        async with tenant_session(user_id) as session:
            await service.require_manage(session, workspace_id)
    except service.NotFound as exc:
        raise HTTPException(404, "Workspace not found") from exc
    except service.Forbidden as exc:
        raise HTTPException(403, str(exc)) from exc

    nonce = secrets.token_urlsafe(24)
    state = tokens.sign(
        {"n": nonce, "ws": str(workspace_id), "uid": str(user_id)}, STATE_MAX_AGE, "google_ads"
    )
    response = RedirectResponse(gateway.authorization_url(state=nonce), status_code=302)
    response.set_cookie(
        STATE_COOKIE,
        state,
        max_age=STATE_MAX_AGE,
        httponly=True,
        secure=get_settings().secure_cookies,
        samesite="lax",
        path="/integrations/google-ads",
    )
    return response


@oauth_router.get("/callback")
async def callback(
    user_id: UserId,
    gateway: Gateway,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    gm_google_ads_state: Annotated[str | None, Cookie()] = None,
):
    stored = tokens.verify(gm_google_ads_state, "google_ads")
    if (
        not stored
        or not state
        or not secrets.compare_digest(stored["n"], state)
        or stored.get("uid") != str(user_id)
    ):
        raise HTTPException(400, "The Google sign-in link expired or is invalid. Please try again.")
    workspace_id = uuid.UUID(stored["ws"])

    def done(**params: str) -> RedirectResponse:
        response = RedirectResponse(_workspace_page(workspace_id, **params), status_code=302)
        response.delete_cookie(STATE_COOKIE, path="/integrations/google-ads")
        return response

    if error or not code:
        return done(google_ads_error="cancelled")
    _require_configured()
    try:
        grant = await gateway.exchange_code(code)
    except GoogleError:
        return done(google_ads_error="failed")
    if ADWORDS_SCOPE not in grant.scopes:
        # Google lets users untick scopes. Without this one we can do nothing.
        await gateway.revoke(grant.refresh_token)
        return done(google_ads_error="scope")

    try:
        async with tenant_session(user_id) as session:
            integration_id = await service.save_grant(session, user_id, workspace_id, grant)
            await audit.record(
                session, "google_ads.connected", actor=user_id, workspace_id=workspace_id
            )
        await service.store_credential(integration_id, workspace_id, grant)
    except (service.NotFound, service.Forbidden):
        await gateway.revoke(grant.refresh_token)
        return done(google_ads_error="forbidden")
    except crypto.CredentialKeyError:
        log.exception("credential encryption failed")
        await gateway.revoke(grant.refresh_token)
        return done(google_ads_error="failed")

    log.info("google ads connected", extra={"workspace_id": str(workspace_id)})
    outcome = await service.refresh_accounts(gateway, workspace_id)
    if outcome.status == "connected":
        await planner.plan("manual", workspace_id=workspace_id)  # e.g. after a reconnect
    return done(google_ads="connected")


# --- Portal API --------------------------------------------------------------


class AdAccountOut(BaseModel):
    customer_id: str  # as Google shows it: 123-456-7890
    name: str | None
    currency_code: str | None
    time_zone: str | None
    is_manager: bool
    is_test_account: bool
    google_status: str | None
    manager_customer_id: str | None
    level: int
    accessible: bool
    selectable: bool
    selected: bool
    history_months: int


class ConnectionOut(BaseModel):
    workspace_id: uuid.UUID
    configured: bool
    # Names of the server settings that are still empty (never their values).
    missing_settings: list[str]
    can_manage: bool
    status: Literal["not_connected", "connected", "needs_reconnect", "error", "disconnected"]
    google_email: str | None
    connected_at: datetime | None
    accounts_refreshed_at: datetime | None
    last_error: str | None
    default_history_months: int = DEFAULT_HISTORY_MONTHS
    max_daily_history_months: int = MAX_DAILY_HISTORY_MONTHS
    max_history_months: int = MAX_HISTORY_MONTHS
    accounts: list[AdAccountOut]


def format_customer_id(value: int | None) -> str | None:
    if value is None:
        return None
    digits = f"{value:010d}"
    return f"{digits[:3]}-{digits[3:6]}-{digits[6:]}"


def parse_customer_id(value: str) -> int:
    digits = value.replace("-", "").strip()
    if not digits.isdigit() or len(digits) > 10:
        raise HTTPException(422, f"Invalid customer id: {value}")
    return int(digits)


def _account_out(a: AdAccount) -> AdAccountOut:
    return AdAccountOut(
        customer_id=format_customer_id(a.customer_id) or "",
        name=a.name,
        currency_code=a.currency_code,
        time_zone=a.time_zone,
        is_manager=a.is_manager,
        is_test_account=a.is_test_account,
        google_status=a.google_status,
        manager_customer_id=format_customer_id(a.manager_customer_id),
        level=a.level,
        accessible=a.accessible,
        selectable=a.accessible and not a.is_manager,
        selected=a.selected,
        history_months=a.history_months,
    )


async def _connection_out(user_id: uuid.UUID, workspace_id: uuid.UUID) -> ConnectionOut:
    try:
        async with tenant_session(user_id) as session:
            integration, accounts = await service.get_connection(session, workspace_id)
            manage = await service.can_manage(session, workspace_id)
            role = await permissions.workspace_role(session, workspace_id)
    except service.NotFound as exc:
        raise HTTPException(404, "Workspace not found") from exc
    i: Integration | None = integration
    # Client viewers see that data is connected, not whose Google login it is.
    internal = permissions.can(role, "view_integrations")
    return ConnectionOut(
        workspace_id=workspace_id,
        configured=get_settings().google_ads_configured,
        missing_settings=get_settings().google_ads_missing_settings,
        can_manage=manage,
        status=i.status.value if i else "not_connected",
        google_email=i.external_user_email if i and internal else None,
        connected_at=i.connected_at if i else None,
        accounts_refreshed_at=i.accounts_refreshed_at if i else None,
        last_error=i.last_error if i else None,
        accounts=[_account_out(a) for a in accounts] if i else [],
    )


@api_router.get("", response_model=ConnectionOut)
async def get_connection(workspace_id: uuid.UUID, user_id: UserId) -> ConnectionOut:
    return await _connection_out(user_id, workspace_id)


@api_router.post("/refresh", response_model=ConnectionOut)
async def refresh(workspace_id: uuid.UUID, user_id: UserId, gateway: Gateway) -> ConnectionOut:
    _require_configured()
    try:
        async with tenant_session(user_id) as session:
            await service.require_manage(session, workspace_id)
        await service.refresh_accounts(gateway, workspace_id)
    except service.NotFound as exc:
        raise HTTPException(404, "No Google Ads connection for this workspace") from exc
    except service.Forbidden as exc:
        raise HTTPException(403, str(exc)) from exc
    except crypto.CredentialKeyError as exc:
        log.exception("credential decryption failed")
        raise HTTPException(500, "Stored Google credential cannot be read; reconnect.") from exc
    return await _connection_out(user_id, workspace_id)


class AccountChoiceIn(BaseModel):
    customer_id: str
    selected: bool
    history_months: int = Field(default=DEFAULT_HISTORY_MONTHS, ge=1, le=MAX_HISTORY_MONTHS)


class SelectionIn(BaseModel):
    accounts: list[AccountChoiceIn] = Field(max_length=500)


@api_router.put("/accounts", response_model=ConnectionOut)
async def update_accounts(
    workspace_id: uuid.UUID, body: SelectionIn, user_id: UserId
) -> ConnectionOut:
    choices = [
        service.AccountChoice(
            customer_id=parse_customer_id(c.customer_id),
            selected=c.selected,
            history_months=c.history_months,
        )
        for c in body.accounts
    ]
    try:
        async with tenant_session(user_id) as session:
            await service.update_selection(session, workspace_id, choices)
            await audit.record(
                session,
                "google_ads.accounts_updated",
                actor=user_id,
                workspace_id=workspace_id,
                details={
                    "selected": [format_customer_id(c.customer_id) for c in choices if c.selected]
                },
            )
    except service.NotFound as exc:
        raise HTTPException(404, "No Google Ads connection for this workspace") from exc
    except service.Forbidden as exc:
        raise HTTPException(403, str(exc)) from exc
    except service.InvalidSelection as exc:
        raise HTTPException(422, str(exc)) from exc
    # Start importing newly picked accounts right away (the sync worker picks it up).
    await planner.plan("manual", workspace_id=workspace_id, only_new=True)
    return await _connection_out(user_id, workspace_id)


@api_router.delete("", response_model=ConnectionOut)
async def disconnect(workspace_id: uuid.UUID, user_id: UserId, gateway: Gateway) -> ConnectionOut:
    try:
        async with tenant_session(user_id) as session:
            await service.disconnect(session, gateway, workspace_id)
            await audit.record(
                session, "google_ads.disconnected", actor=user_id, workspace_id=workspace_id
            )
    except service.NotFound as exc:
        raise HTTPException(404, "No Google Ads connection for this workspace") from exc
    except service.Forbidden as exc:
        raise HTTPException(403, str(exc)) from exc
    return await _connection_out(user_id, workspace_id)
