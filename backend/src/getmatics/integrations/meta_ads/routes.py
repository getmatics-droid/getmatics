"""Meta Ads connection endpoints (mirror the Google Ads ones).

Browser redirects (not JSON):
  GET /integrations/meta-ads/connect?workspace_id=...   start Facebook Login for Business
  GET /integrations/meta-ads/callback                    Meta returns here

Portal API (JSON):
  GET    /api/workspaces/{id}/meta-ads                       state, ad accounts, its logins
  POST   /api/workspaces/{id}/meta-ads/refresh               re-read the ad account lists
  PUT    /api/workspaces/{id}/meta-ads/accounts              choose (or move in) accounts
  POST   /api/workspaces/{id}/meta-ads/accounts/{id}/keep-here     resolve a duplicate
  POST   /api/workspaces/{id}/meta-ads/accounts/{id}/delete-data   delete imported data
  PUT    /api/workspaces/{id}/meta-ads/accounts/{id}/conversion-events  what counts
  DELETE /api/workspaces/{id}/meta-ads/logins/{login_id}     disconnect a Meta login
"""

from __future__ import annotations

import logging
import secrets
import uuid
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from getmatics import audit
from getmatics.auth import tokens
from getmatics.auth.routes import current_user_id
from getmatics.config import get_settings
from getmatics.db import system_session, tenant_session
from getmatics.integrations import crypto, service
from getmatics.integrations.meta_ads import reports
from getmatics.integrations.meta_ads import service as meta_service
from getmatics.integrations.meta_ads.gateway import ADS_READ, MetaAdsGateway, MetaError
from getmatics.integrations.models import (
    DEFAULT_HISTORY_MONTHS,
    MAX_META_HISTORY_MONTHS,
    META_ADS_PROVIDER,
    Integration,
    IntegrationCredential,
)
from getmatics.integrations.routes import (
    ConnectionExtras,
    ConnectionOut,
    DeleteData,
    EventOption,
    _connection_out,
    _workspace_page,
    format_customer_id,
    parse_customer_id,
)
from getmatics.sync import planner

log = logging.getLogger(__name__)

META = META_ADS_PROVIDER
STATE_COOKIE = "gm_meta_ads_state"
STATE_MAX_AGE = 600
COOKIE_PATH = "/integrations/meta-ads"

UserId = Annotated[uuid.UUID, Depends(current_user_id)]

oauth_router = APIRouter(prefix="/integrations/meta-ads", tags=["meta-ads"])
api_router = APIRouter(prefix="/api/workspaces/{workspace_id}/meta-ads", tags=["meta-ads"])


def get_gateway(request: Request) -> MetaAdsGateway:
    return request.app.state.meta_ads


Gateway = Annotated[MetaAdsGateway, Depends(get_gateway)]


def _require_configured() -> None:
    missing = get_settings().meta_ads_missing_settings
    if missing:
        raise HTTPException(
            503, f"Meta Ads is not configured on this server. Missing: {', '.join(missing)}."
        )


def _cid(value: str) -> int:
    return parse_customer_id(value, META)


async def _out(user_id: uuid.UUID, workspace_id: uuid.UUID) -> ConnectionOut:
    async with system_session() as sys:
        expiry = dict(
            (
                await sys.execute(
                    select(IntegrationCredential.integration_id, IntegrationCredential.expires_at)
                    .join(Integration, Integration.id == IntegrationCredential.integration_id)
                    .where(Integration.provider == META)
                )
            ).all()
        )
    extras = ConnectionExtras(
        expires_at=expiry,
        event_options=[
            EventOption(
                key=e.key, label=e.label, default=e.key in reports.DEFAULT_CONVERSION_EVENTS
            )
            for e in reports.EVENTS.values()
        ],
    )
    return await _connection_out(user_id, workspace_id, META, extras)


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
        {"n": nonce, "ws": str(workspace_id), "uid": str(user_id)}, STATE_MAX_AGE, "meta_ads"
    )
    response = RedirectResponse(gateway.authorization_url(state=nonce), status_code=302)
    response.set_cookie(
        STATE_COOKIE,
        state,
        max_age=STATE_MAX_AGE,
        httponly=True,
        secure=get_settings().secure_cookies,
        samesite="lax",
        path=COOKIE_PATH,
    )
    return response


@oauth_router.get("/callback")
async def callback(
    user_id: UserId,
    gateway: Gateway,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    gm_meta_ads_state: Annotated[str | None, Cookie()] = None,
):
    stored = tokens.verify(gm_meta_ads_state, "meta_ads")
    if (
        not stored
        or not state
        or not secrets.compare_digest(stored["n"], state)
        or stored.get("uid") != str(user_id)
    ):
        raise HTTPException(400, "The Meta sign-in link expired or is invalid. Please try again.")
    workspace_id = uuid.UUID(stored["ws"])

    def done(**params: str) -> RedirectResponse:
        response = RedirectResponse(_workspace_page(workspace_id, **params), status_code=302)
        response.delete_cookie(STATE_COOKIE, path=COOKIE_PATH)
        return response

    if error or not code:
        return done(meta_ads_error="cancelled")
    _require_configured()
    try:
        grant = await gateway.exchange_code(code)
    except MetaError:
        return done(meta_ads_error="failed")
    if ADS_READ not in grant.scopes:
        await meta_service.discard(gateway, grant)
        return done(meta_ads_error="scope")

    try:
        async with tenant_session(user_id) as session:
            integration_id = await meta_service.save_grant(session, user_id, workspace_id, grant)
            await audit.record(
                session, "meta_ads.connected", actor=user_id, workspace_id=workspace_id
            )
    except (service.NotFound, service.Forbidden):
        await meta_service.discard(gateway, grant)
        return done(meta_ads_error="forbidden")
    except crypto.CredentialKeyError:
        log.exception("credential encryption failed")
        await meta_service.discard(gateway, grant)
        return done(meta_ads_error="failed")

    log.info("meta ads connected", extra={"workspace_id": str(workspace_id)})
    outcome = await meta_service.refresh_accounts(gateway, integration_id)
    if outcome.status == "connected":
        await planner.plan("manual", workspace_id=workspace_id)  # e.g. after a reconnect
    return done(meta_ads="connected")


# --- Portal API --------------------------------------------------------------


@api_router.get("", response_model=ConnectionOut)
async def get_connection(workspace_id: uuid.UUID, user_id: UserId) -> ConnectionOut:
    return await _out(user_id, workspace_id)


@api_router.post("/refresh", response_model=ConnectionOut)
async def refresh(workspace_id: uuid.UUID, user_id: UserId, gateway: Gateway) -> ConnectionOut:
    _require_configured()
    try:
        async with tenant_session(user_id) as session:
            ids = await service.refreshable(session, user_id, workspace_id, META)
        if not ids:
            raise service.NotFound("meta ads connection")
        for integration_id in ids:
            await meta_service.refresh_accounts(gateway, integration_id)
    except service.NotFound as exc:
        raise HTTPException(404, "No Meta Ads connection for this workspace") from exc
    except service.Forbidden as exc:
        raise HTTPException(403, str(exc)) from exc
    except crypto.CredentialKeyError as exc:
        log.exception("credential decryption failed")
        raise HTTPException(500, "Stored Meta credential cannot be read; reconnect.") from exc
    return await _out(user_id, workspace_id)


class AccountChoiceIn(BaseModel):
    customer_id: str
    selected: bool
    history_months: int = Field(default=DEFAULT_HISTORY_MONTHS, ge=1, le=MAX_META_HISTORY_MONTHS)
    move: bool = False


class SelectionIn(BaseModel):
    accounts: list[AccountChoiceIn] = Field(max_length=500)


@api_router.put("/accounts", response_model=ConnectionOut)
async def update_accounts(
    workspace_id: uuid.UUID, body: SelectionIn, user_id: UserId
) -> ConnectionOut:
    choices = [
        service.AccountChoice(
            customer_id=_cid(c.customer_id),
            selected=c.selected,
            history_months=c.history_months,
            move=c.move,
        )
        for c in body.accounts
    ]
    try:
        async with tenant_session(user_id) as session:
            moved = await service.update_selection(session, user_id, workspace_id, choices, META)
            await audit.record(
                session,
                "meta_ads.accounts_updated",
                actor=user_id,
                workspace_id=workspace_id,
                details={
                    "selected": [
                        format_customer_id(c.customer_id, META) for c in choices if c.selected
                    ],
                    "moved_in": moved,
                },
            )
    except service.NotFound as exc:
        raise HTTPException(404, "No Meta Ads connection for this workspace") from exc
    except service.Forbidden as exc:
        raise HTTPException(403, str(exc)) from exc
    except service.InOtherWorkspace as exc:
        raise HTTPException(409, str(exc)) from exc
    except service.InvalidSelection as exc:
        raise HTTPException(422, str(exc)) from exc
    await planner.plan("manual", workspace_id=workspace_id, only_new=True)
    return await _out(user_id, workspace_id)


@api_router.post("/accounts/{customer_id}/keep-here", response_model=ConnectionOut)
async def keep_here(workspace_id: uuid.UUID, customer_id: str, user_id: UserId) -> ConnectionOut:
    cid = _cid(customer_id)
    try:
        async with tenant_session(user_id) as session:
            others = await service.keep_here(session, user_id, workspace_id, cid, META)
            await audit.record(
                session,
                "meta_ads.accounts_updated",
                actor=user_id,
                workspace_id=workspace_id,
                details={"kept_here": str(cid), "removed_from": len(others)},
            )
    except service.NotFound as exc:
        raise HTTPException(404, "Workspace not found") from exc
    except service.Forbidden as exc:
        raise HTTPException(403, str(exc)) from exc
    except service.InvalidSelection as exc:
        raise HTTPException(422, str(exc)) from exc
    return await _out(user_id, workspace_id)


@api_router.post("/accounts/{customer_id}/delete-data", response_model=ConnectionOut)
async def delete_data(
    workspace_id: uuid.UUID, customer_id: str, body: DeleteData, user_id: UserId
) -> ConnectionOut:
    cid = _cid(customer_id)
    typed = body.confirm.strip().removeprefix("act_")
    if not typed.isdigit() or int(typed) != cid:
        raise HTTPException(422, "Type the account ID to confirm")
    try:
        async with tenant_session(user_id) as session:
            name, rows = await service.delete_account_data(
                session, user_id, workspace_id, cid, META
            )
            await audit.record(
                session,
                "meta_ads.data_deleted",
                actor=user_id,
                workspace_id=workspace_id,
                target=name,
                details={"account": str(cid), "rows": rows},
            )
    except service.NotFound as exc:
        raise HTTPException(404, "Account not found in this workspace") from exc
    except service.Forbidden as exc:
        raise HTTPException(403, str(exc)) from exc
    except service.ImportRunning as exc:
        raise HTTPException(409, str(exc)) from exc
    return await _out(user_id, workspace_id)


class EventsIn(BaseModel):
    events: list[str] = Field(min_length=1, max_length=len(reports.EVENTS))


@api_router.put("/accounts/{customer_id}/conversion-events", response_model=ConnectionOut)
async def set_conversion_events(
    workspace_id: uuid.UUID, customer_id: str, body: EventsIn, user_id: UserId
) -> ConnectionOut:
    """Which Meta events count as conversions for this ad account. Its figures are
    imported again with the new choice."""
    cid = _cid(customer_id)
    try:
        async with tenant_session(user_id) as session:
            account = await meta_service.set_conversion_events(
                session, workspace_id, cid, body.events
            )
            await audit.record(
                session,
                "meta_ads.conversion_events_updated",
                actor=user_id,
                workspace_id=workspace_id,
                target=account.name,
                details={"account": str(cid), "events": account.conversion_events},
            )
    except service.NotFound as exc:
        raise HTTPException(404, "Account not found in this workspace") from exc
    except service.Forbidden as exc:
        raise HTTPException(403, str(exc)) from exc
    except service.InvalidSelection as exc:
        raise HTTPException(422, str(exc)) from exc
    await planner.plan("manual", workspace_id=workspace_id)
    return await _out(user_id, workspace_id)


@api_router.delete("/logins/{integration_id}", response_model=ConnectionOut)
async def disconnect(
    workspace_id: uuid.UUID, integration_id: uuid.UUID, user_id: UserId, gateway: Gateway
) -> ConnectionOut:
    """Disconnect one of this workspace's Meta logins (it stops importing the login's
    accounts; imported data stays). Other workspaces' connections keep working."""
    try:
        async with tenant_session(user_id) as session:
            if not await service.can_read(session, workspace_id):
                raise service.NotFound("workspace")
            org = await service.organization_of(session, workspace_id)
            login = await session.get(Integration, integration_id)
            if login is None or login.workspace_id != workspace_id or login.provider != META:
                raise service.NotFound("meta ads connection")
            meta_user_id = (login.external_user_email or "").rpartition("(")[2].rstrip(")")
            shared = await meta_service.used_elsewhere(meta_user_id, integration_id)
            await service.disconnect(session, user_id, gateway, integration_id, revoke=not shared)
            await audit.record(
                session,
                "meta_ads.disconnected",
                actor=user_id,
                organization_id=org,
                workspace_id=workspace_id,
            )
    except service.NotFound as exc:
        raise HTTPException(404, "No such Meta login in this workspace") from exc
    except service.Forbidden as exc:
        raise HTTPException(403, str(exc)) from exc
    return await _out(user_id, workspace_id)
