"""Google Ads connection endpoints.

Browser redirects (not JSON):
  GET /integrations/google-ads/connect?workspace_id=...   start Google OAuth
  GET /integrations/google-ads/callback                    Google returns here

Portal API (JSON):
  GET    /api/workspaces/{id}/google-ads                     state, accounts, org logins
  POST   /api/workspaces/{id}/google-ads/refresh             re-read the account lists
  PUT    /api/workspaces/{id}/google-ads/accounts            choose (or move in) accounts
  POST   /api/workspaces/{id}/google-ads/accounts/{cid}/keep-here   resolve a duplicate
  DELETE /api/workspaces/{id}/google-ads/logins/{login_id}   disconnect a Google login

Google logins belong to the organization; connecting from a workspace adds the login
to its organization (or reconnects it, matched by email).
"""

from __future__ import annotations

import logging
import secrets
import uuid
from dataclasses import dataclass, field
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
    GOOGLE_ADS_PROVIDER,
    MAX_DAILY_HISTORY_MONTHS,
    MAX_HISTORY_MONTHS,
    MAX_META_HISTORY_MONTHS,
    META_ADS_PROVIDER,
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
    except (service.NotFound, service.Forbidden):
        await gateway.revoke(grant.refresh_token)
        return done(google_ads_error="forbidden")
    except crypto.CredentialKeyError:
        log.exception("credential encryption failed")
        await gateway.revoke(grant.refresh_token)
        return done(google_ads_error="failed")

    log.info("google ads connected", extra={"workspace_id": str(workspace_id)})
    outcome = await service.refresh_accounts(gateway, integration_id)
    if outcome.status == "connected":
        await planner.plan("manual", workspace_id=workspace_id)  # e.g. after a reconnect
    return done(google_ads="connected")


# --- Portal API --------------------------------------------------------------


class AdAccountOut(BaseModel):
    # As the platform shows it: Google 123-456-7890, Meta the digits after "act_".
    customer_id: str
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
    # Where else the account is. Moving it here brings its imported history along.
    other_workspace_id: uuid.UUID | None = None
    other_workspace_name: str | None = None
    other_selected: bool = False
    # Also imported in these workspaces (from before one account = one workspace).
    also_in: list[str] = []
    google_email: str | None = None
    # Meta: the business portfolio the account was found through, and the events
    # counted as conversions (None: the default, purchases and leads).
    business_name: str | None = None
    conversion_events: list[str] | None = None


class LoginOut(BaseModel):
    id: uuid.UUID
    google_email: str | None
    status: Literal["connected", "needs_reconnect", "error", "disconnected"]
    connected_at: datetime | None
    accounts_refreshed_at: datetime | None
    last_error: str | None
    can_manage: bool
    # Meta user tokens stop working after about 60 days (None: no end date).
    expires_at: datetime | None = None


class EventOption(BaseModel):
    key: str
    label: str
    default: bool


class ConnectionOut(BaseModel):
    workspace_id: uuid.UUID
    organization_id: uuid.UUID
    platform: Literal["google_ads", "meta_ads"] = "google_ads"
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
    # The organization's logins on this platform (shared by all its workspaces).
    logins: list[LoginOut] = []
    # Meta: the events that can count as conversions.
    conversion_event_options: list[EventOption] = []


def format_customer_id(value: int | None, platform: str = GOOGLE_ADS_PROVIDER) -> str | None:
    if value is None:
        return None
    if platform == META_ADS_PROVIDER:
        return str(value)
    digits = f"{value:010d}"
    return f"{digits[:3]}-{digits[3:6]}-{digits[6:]}"


def parse_customer_id(value: str, platform: str = GOOGLE_ADS_PROVIDER) -> int:
    digits = value.replace("-", "").strip()
    if platform == META_ADS_PROVIDER:
        digits = digits.removeprefix("act_")
    limit = 20 if platform == META_ADS_PROVIDER else 10
    if not digits.isdigit() or len(digits) > limit:
        raise HTTPException(422, f"Invalid account id: {value}")
    return int(digits)


@dataclass
class ConnectionExtras:
    """Platform-specific details for the connection answer (Meta)."""

    expires_at: dict[uuid.UUID, datetime | None] = field(default_factory=dict)
    event_options: list[EventOption] = field(default_factory=list)


def _account_out(
    v: service.AccountView,
    names: dict,
    emails: dict,
    internal: bool,
    platform: str = GOOGLE_ADS_PROVIDER,
) -> AdAccountOut:
    a = v.account
    other = v.other_workspace_id
    return AdAccountOut(
        customer_id=format_customer_id(a.customer_id, platform) or "",
        name=a.name,
        currency_code=a.currency_code,
        time_zone=a.time_zone,
        is_manager=a.is_manager,
        is_test_account=a.is_test_account,
        google_status=a.google_status,
        manager_customer_id=format_customer_id(a.manager_customer_id, platform),
        level=a.level,
        accessible=a.accessible,
        selectable=a.accessible and not a.is_manager,
        selected=v.here and a.selected,
        history_months=a.history_months,
        other_workspace_id=other,
        other_workspace_name=names.get(other) if other else None,
        other_selected=v.other_selected,
        also_in=[names.get(w, "another workspace") for w in v.also_selected_in],
        google_email=emails.get(a.integration_id) if internal else None,
        business_name=a.manager_name if platform == META_ADS_PROVIDER else None,
        conversion_events=a.conversion_events if platform == META_ADS_PROVIDER else None,
    )


async def _connection_out(
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    platform: str = GOOGLE_ADS_PROVIDER,
    extras: ConnectionExtras | None = None,
) -> ConnectionOut:
    try:
        async with tenant_session(user_id) as session:
            conn = await service.get_connection(session, user_id, workspace_id, platform)
            manage = await service.can_manage(session, workspace_id)
            role = await permissions.workspace_role(session, workspace_id)
    except service.NotFound as exc:
        raise HTTPException(404, "Workspace not found") from exc
    # Client viewers see that data is connected, not whose Google login it is, and
    # only the accounts in their workspace.
    internal = permissions.can(role, "view_integrations")
    i: Integration | None = conn.primary
    emails = {x.id: x.external_user_email for x in conn.integrations}
    views = conn.accounts if manage else [v for v in conn.accounts if v.here and v.account.selected]
    settings = get_settings()
    meta = platform == META_ADS_PROVIDER
    extras = extras or ConnectionExtras()
    return ConnectionOut(
        workspace_id=workspace_id,
        organization_id=conn.organization_id,
        platform=platform,
        configured=settings.meta_ads_configured if meta else settings.google_ads_configured,
        missing_settings=(
            settings.meta_ads_missing_settings if meta else settings.google_ads_missing_settings
        ),
        can_manage=manage,
        status=conn.status.value if conn.status else "not_connected",
        google_email=i.external_user_email if i and internal else None,
        connected_at=i.connected_at if i else None,
        accounts_refreshed_at=i.accounts_refreshed_at if i else None,
        last_error=i.last_error if i else None,
        max_daily_history_months=MAX_META_HISTORY_MONTHS if meta else MAX_DAILY_HISTORY_MONTHS,
        max_history_months=MAX_META_HISTORY_MONTHS if meta else MAX_HISTORY_MONTHS,
        accounts=[
            _account_out(v, conn.workspace_names, emails, internal, platform)
            for v in views
        ],
        logins=[
            LoginOut(
                id=x.id,
                google_email=x.external_user_email,
                status=x.status.value,
                connected_at=x.connected_at,
                accounts_refreshed_at=x.accounts_refreshed_at,
                last_error=x.last_error,
                can_manage=x.id in conn.can_manage_ids,
                expires_at=extras.expires_at.get(x.id),
            )
            for x in conn.integrations
        ]
        if internal
        else [],
        conversion_event_options=extras.event_options,
    )


@api_router.get("", response_model=ConnectionOut)
async def get_connection(workspace_id: uuid.UUID, user_id: UserId) -> ConnectionOut:
    return await _connection_out(user_id, workspace_id)


@api_router.post("/refresh", response_model=ConnectionOut)
async def refresh(workspace_id: uuid.UUID, user_id: UserId, gateway: Gateway) -> ConnectionOut:
    _require_configured()
    try:
        async with tenant_session(user_id) as session:
            ids = await service.refreshable(session, user_id, workspace_id)
        if not ids:
            raise service.NotFound("google ads connection")
        for integration_id in ids:
            await service.refresh_accounts(gateway, integration_id)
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
    # Confirms taking the account (and its history) from the workspace it is in.
    move: bool = False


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
            move=c.move,
        )
        for c in body.accounts
    ]
    try:
        async with tenant_session(user_id) as session:
            moved = await service.update_selection(session, user_id, workspace_id, choices)
            await audit.record(
                session,
                "google_ads.accounts_updated",
                actor=user_id,
                workspace_id=workspace_id,
                details={
                    "selected": [format_customer_id(c.customer_id) for c in choices if c.selected],
                    "moved_in": moved,
                },
            )
    except service.NotFound as exc:
        raise HTTPException(404, "No Google Ads connection for this workspace") from exc
    except service.Forbidden as exc:
        raise HTTPException(403, str(exc)) from exc
    except service.InOtherWorkspace as exc:
        raise HTTPException(409, str(exc)) from exc
    except service.InvalidSelection as exc:
        raise HTTPException(422, str(exc)) from exc
    # Start importing newly picked accounts right away (the sync worker picks it up).
    await planner.plan("manual", workspace_id=workspace_id, only_new=True)
    return await _connection_out(user_id, workspace_id)


@api_router.post("/accounts/{customer_id}/keep-here", response_model=ConnectionOut)
async def keep_here(workspace_id: uuid.UUID, customer_id: str, user_id: UserId) -> ConnectionOut:
    cid = parse_customer_id(customer_id)
    try:
        async with tenant_session(user_id) as session:
            others = await service.keep_here(session, user_id, workspace_id, cid)
            await audit.record(
                session,
                "google_ads.accounts_updated",
                actor=user_id,
                workspace_id=workspace_id,
                details={"kept_here": format_customer_id(cid), "removed_from": len(others)},
            )
    except service.NotFound as exc:
        raise HTTPException(404, "Workspace not found") from exc
    except service.Forbidden as exc:
        raise HTTPException(403, str(exc)) from exc
    except service.InvalidSelection as exc:
        raise HTTPException(422, str(exc)) from exc
    return await _connection_out(user_id, workspace_id)


class DeleteData(BaseModel):
    # The account id typed back by the person, as a guard against a slip.
    confirm: str


@api_router.post("/accounts/{customer_id}/delete-data", response_model=ConnectionOut)
async def delete_data(
    workspace_id: uuid.UUID, customer_id: str, body: DeleteData, user_id: UserId
) -> ConnectionOut:
    """Owners and admins: permanently delete one account's imported data here."""
    cid = parse_customer_id(customer_id)
    typed = body.confirm.replace("-", "").strip()
    if not typed.isdigit() or int(typed) != cid:
        raise HTTPException(422, "Type the account ID to confirm")
    try:
        async with tenant_session(user_id) as session:
            name, rows = await service.delete_account_data(session, user_id, workspace_id, cid)
            await audit.record(
                session,
                "google_ads.data_deleted",
                actor=user_id,
                workspace_id=workspace_id,
                target=name,
                details={"account": format_customer_id(cid), "rows": rows},
            )
    except service.NotFound as exc:
        raise HTTPException(404, "Account not found in this workspace") from exc
    except service.Forbidden as exc:
        raise HTTPException(403, str(exc)) from exc
    except service.ImportRunning as exc:
        raise HTTPException(409, str(exc)) from exc
    return await _connection_out(user_id, workspace_id)


@api_router.delete("/logins/{integration_id}", response_model=ConnectionOut)
async def disconnect(
    workspace_id: uuid.UUID, integration_id: uuid.UUID, user_id: UserId, gateway: Gateway
) -> ConnectionOut:
    """Disconnect one of the organization's Google logins (every workspace using it
    stops importing; imported data stays)."""
    try:
        async with tenant_session(user_id) as session:
            if not await service.can_read(session, workspace_id):
                raise service.NotFound("workspace")
            org = await service.organization_of(session, workspace_id)
            login = await session.get(Integration, integration_id)
            if login is None or login.organization_id != org:
                raise service.NotFound("google ads connection")
            affected = await service.disconnect(session, user_id, gateway, integration_id)
            await audit.record(
                session,
                "google_ads.disconnected",
                actor=user_id,
                organization_id=org,
                workspace_id=workspace_id,
                details={"workspaces_affected": len(affected)},
            )
    except service.NotFound as exc:
        raise HTTPException(404, "No such Google login in this organization") from exc
    except service.Forbidden as exc:
        raise HTTPException(403, str(exc)) from exc
    return await _connection_out(user_id, workspace_id)
