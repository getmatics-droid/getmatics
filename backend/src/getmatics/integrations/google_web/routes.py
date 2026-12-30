"""Google Analytics and Search Console endpoints.

Browser redirects (not JSON):
  GET /integrations/google/connect?workspace_id=...&product=analytics|search_console
  GET /integrations/google/callback                    Google returns here

Portal API (JSON):
  GET    /api/workspaces/{id}/web-sources                       logins and sources
  GET    /api/workspaces/{id}/web-sources/available?product=    what the logins can read
  POST   /api/workspaces/{id}/web-sources                       add a property or site
  PUT    /api/workspaces/{id}/web-sources/{source_id}           history depth
  POST   /api/workspaces/{id}/web-sources/{source_id}/sync      refresh now
  DELETE /api/workspaces/{id}/web-sources/{source_id}           remove (and its data)
  DELETE /api/workspaces/{id}/web-sources/logins/{login_id}     disconnect a Google login
"""

from __future__ import annotations

import logging
import secrets
import uuid
from datetime import date, datetime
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
from getmatics.integrations import crypto
from getmatics.integrations import service as gservice
from getmatics.integrations.google_ads.gateway import GoogleError
from getmatics.integrations.google_web import models as m
from getmatics.integrations.google_web import service
from getmatics.integrations.google_web.gateway import SCOPE_FOR, GoogleWebGateway
from getmatics.tenancy import permissions

log = logging.getLogger(__name__)

STATE_COOKIE = "gm_google_web_state"
STATE_MAX_AGE = 600

UserId = Annotated[uuid.UUID, Depends(current_user_id)]
Product = Literal["analytics", "search_console"]

oauth_router = APIRouter(prefix="/integrations/google", tags=["google-web"])
api_router = APIRouter(prefix="/api/workspaces/{workspace_id}/web-sources", tags=["google-web"])


def get_gateway(request: Request) -> GoogleWebGateway:
    return request.app.state.google_web


Gateway = Annotated[GoogleWebGateway, Depends(get_gateway)]


async def _allowed(user_id: uuid.UUID) -> bool:
    """Google Analytics / Search Console are switched on for this person (see
    Settings.google_web_access)."""
    from sqlalchemy import select

    from getmatics.db import system_session
    from getmatics.tenancy.models import User

    async with system_session() as s:
        email = await s.scalar(select(User.email).where(User.id == user_id))
    return get_settings().google_web_allowed(email)


async def _require_allowed(user_id: uuid.UUID) -> None:
    if not await _allowed(user_id):
        raise HTTPException(404, "Not available")


def _page(workspace_id: uuid.UUID | str, **params: str) -> str:
    return "/app/workspace/?" + urlencode({"id": str(workspace_id), "tab": "data", **params})


# --- OAuth redirects -------------------------------------------------------


@oauth_router.get("/connect")
async def connect(workspace_id: uuid.UUID, product: Product, user_id: UserId, gateway: Gateway):
    settings = get_settings()
    await _require_allowed(user_id)
    if settings.google_ads_missing_settings:
        raise HTTPException(503, "Google sign-in is not configured on this server.")
    try:
        async with tenant_session(user_id) as session:
            await gservice.require_manage(session, workspace_id)
    except gservice.NotFound as exc:
        raise HTTPException(404, "Workspace not found") from exc
    except gservice.Forbidden as exc:
        raise HTTPException(403, str(exc)) from exc
    provider = m.PRODUCTS[product][0]
    nonce = secrets.token_urlsafe(24)
    state = tokens.sign(
        {"n": nonce, "ws": str(workspace_id), "uid": str(user_id), "p": product},
        STATE_MAX_AGE,
        "google_web",
    )
    response = RedirectResponse(
        gateway.authorization_url(nonce, SCOPE_FOR[provider]), status_code=302
    )
    response.set_cookie(
        STATE_COOKIE,
        state,
        max_age=STATE_MAX_AGE,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
        path="/integrations/google",
    )
    return response


@oauth_router.get("/callback")
async def callback(
    user_id: UserId,
    gateway: Gateway,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    gm_google_web_state: Annotated[str | None, Cookie()] = None,
):
    stored = tokens.verify(gm_google_web_state, "google_web")
    if (
        not stored
        or not state
        or not secrets.compare_digest(stored["n"], state)
        or stored.get("uid") != str(user_id)
        or stored.get("p") not in m.PRODUCTS
    ):
        raise HTTPException(400, "The Google sign-in link expired or is invalid. Please try again.")
    workspace_id = uuid.UUID(stored["ws"])
    product = stored["p"]
    provider = m.PRODUCTS[product][0]

    def done(result: str) -> RedirectResponse:
        response = RedirectResponse(
            _page(workspace_id, google_web=f"{product}:{result}") + f"#{product}",
            status_code=302,
        )
        response.delete_cookie(STATE_COOKIE, path="/integrations/google")
        return response

    if error or not code:
        return done("cancelled")
    await _require_allowed(user_id)
    try:
        grant = await gateway.exchange_code(code)
    except GoogleError:
        return done("failed")
    if SCOPE_FOR[provider] not in grant.scopes:
        await gateway.revoke(grant.refresh_token)
        return done("scope")
    try:
        async with tenant_session(user_id) as session:
            await service.save_grant(session, user_id, workspace_id, provider, grant)
            await audit.record(
                session, f"{provider}.connected", actor=user_id, workspace_id=workspace_id
            )
    except (gservice.NotFound, gservice.Forbidden):
        await gateway.revoke(grant.refresh_token)
        return done("forbidden")
    except crypto.CredentialKeyError:
        log.exception("credential encryption failed")
        await gateway.revoke(grant.refresh_token)
        return done("failed")
    return done("connected")


# --- Portal API --------------------------------------------------------------

Status = Literal["connected", "needs_reconnect", "error", "disconnected"]


class LoginOut(BaseModel):
    id: uuid.UUID
    product: Product
    email: str | None
    status: Status
    connected_at: datetime | None
    last_error: str | None
    can_manage: bool


class SourceOut(BaseModel):
    id: uuid.UUID
    product: Product
    external_id: str
    name: str | None
    account_name: str | None
    currency_code: str | None
    time_zone: str | None
    login_email: str | None
    status: Status
    sync_state: str
    last_error: str | None
    history_months: int
    max_history_months: int
    history_done: bool
    history_from: date | None
    synced_at: datetime | None
    days: int
    first_day: date | None
    last_day: date | None


class WebSourcesOut(BaseModel):
    workspace_id: uuid.UUID
    # False: switched off for this person on this server (GOOGLE_WEB_ACCESS); the portal
    # hides Google Analytics and Search Console.
    enabled: bool = True
    configured: bool
    can_manage: bool
    logins: list[LoginOut]
    sources: list[SourceOut]


class AvailableItem(BaseModel):
    id: str
    name: str | None = None
    account_name: str | None = None
    permission: str | None = None
    added: bool


class AvailableLogin(BaseModel):
    login_id: uuid.UUID
    email: str | None
    items: list[AvailableItem]
    error: str | None


class SourceIn(BaseModel):
    product: Product
    login_id: uuid.UUID
    external_id: str = Field(min_length=1, max_length=400)
    history_months: int = Field(default=6, ge=1, le=48)


class SourceUpdate(BaseModel):
    history_months: int = Field(ge=1, le=48)


_PRODUCT = {"ga4": "analytics", "gsc": "search_console"}
_PRODUCT_OF_PROVIDER = {m.GA_PROVIDER: "analytics", m.GSC_PROVIDER: "search_console"}


@api_router.get("", response_model=WebSourcesOut)
async def get_sources(workspace_id: uuid.UUID, user_id: UserId):
    async with tenant_session(user_id) as session:
        if not await gservice.can_read(session, workspace_id):
            raise HTTPException(404, "Workspace not found")
        manage = await gservice.can_manage(session, workspace_id)
        role = await permissions.workspace_role(session, workspace_id)
        org = await gservice.organization_of(session, workspace_id)
        admin = await gservice.is_org_admin(session, org)
        logins = await service.logins(session, workspace_id)
        views = await service.list_sources(session, workspace_id)
    internal = permissions.can(role, "view_integrations")
    return WebSourcesOut(
        workspace_id=workspace_id,
        enabled=await _allowed(user_id),
        configured=not get_settings().google_ads_missing_settings,
        can_manage=manage,
        logins=[
            LoginOut(
                id=i.id,
                product=_PRODUCT_OF_PROVIDER[i.provider],
                email=i.external_user_email if internal else None,
                status=i.status.value,
                connected_at=i.connected_at,
                last_error=i.last_error if internal else None,
                can_manage=manage and (admin or i.connected_by == user_id),
            )
            for i in logins
        ]
        if internal
        else [],
        sources=[
            SourceOut(
                id=v.source.id,
                product=_PRODUCT[v.source.kind],
                external_id=v.source.external_id,
                name=v.source.name,
                account_name=v.source.account_name,
                currency_code=v.source.currency_code,
                time_zone=v.source.time_zone,
                login_email=v.login_email if internal else None,
                status=v.status.value,
                sync_state=v.sync_state,
                last_error=v.source.last_error if internal else None,
                history_months=v.source.history_months,
                max_history_months=m.MAX_HISTORY[v.source.kind],
                history_done=v.source.history_done,
                history_from=v.source.history_from,
                synced_at=v.source.synced_at,
                days=v.days,
                first_day=v.first_day,
                last_day=v.last_day,
            )
            for v in views
        ],
    )


async def _act(user_id: uuid.UUID, fn):
    try:
        async with tenant_session(user_id) as session:
            return await fn(session)
    except gservice.NotFound as exc:
        raise HTTPException(404, "Not found") from exc
    except gservice.Forbidden as exc:
        raise HTTPException(403, str(exc)) from exc
    except service.BadRequest as exc:
        raise HTTPException(422, str(exc)) from exc
    except GoogleError as exc:
        raise HTTPException(502, str(exc)) from exc


@api_router.get("/available", response_model=list[AvailableLogin])
async def available(workspace_id: uuid.UUID, product: Product, user_id: UserId, gateway: Gateway):
    await _require_allowed(user_id)
    return await _act(user_id, lambda s: service.available(s, gateway, workspace_id, product))


@api_router.post("", response_model=WebSourcesOut)
async def add_source(workspace_id: uuid.UUID, body: SourceIn, user_id: UserId, gateway: Gateway):
    await _require_allowed(user_id)

    async def fn(s):
        await service.add_source(
            s,
            gateway,
            workspace_id,
            body.product,
            body.login_id,
            body.external_id,
            body.history_months,
        )
        await audit.record(
            s,
            f"{m.PRODUCTS[body.product][0]}.source_added",
            actor=user_id,
            workspace_id=workspace_id,
            target=body.external_id,
        )

    await _act(user_id, fn)
    return await get_sources(workspace_id, user_id)


@api_router.put("/{source_id}", response_model=WebSourcesOut)
async def update_source(
    workspace_id: uuid.UUID, source_id: uuid.UUID, body: SourceUpdate, user_id: UserId
):
    await _act(
        user_id,
        lambda s: service.update_source(s, workspace_id, source_id, body.history_months),
    )
    return await get_sources(workspace_id, user_id)


@api_router.post("/{source_id}/sync", response_model=WebSourcesOut)
async def sync_now(workspace_id: uuid.UUID, source_id: uuid.UUID, user_id: UserId):
    async def fn(s):
        await service.request_sync(s, workspace_id, source_id)
        await audit.record(
            s, "sync.requested", actor=user_id, workspace_id=workspace_id, target=str(source_id)
        )

    await _act(user_id, fn)
    return await get_sources(workspace_id, user_id)


@api_router.delete("/logins/{login_id}", response_model=WebSourcesOut)
async def disconnect_login(
    workspace_id: uuid.UUID, login_id: uuid.UUID, user_id: UserId, gateway: Gateway
):
    async def fn(s):
        await gservice.require_manage(s, workspace_id)
        integration = await service.disconnect_login(s, user_id, gateway, login_id)
        await audit.record(
            s, f"{integration.provider}.disconnected", actor=user_id, workspace_id=workspace_id
        )

    await _act(user_id, fn)
    return await get_sources(workspace_id, user_id)


@api_router.delete("/{source_id}", response_model=WebSourcesOut)
async def remove_source(workspace_id: uuid.UUID, source_id: uuid.UUID, user_id: UserId):
    async def fn(s):
        source = await service.remove_source(s, workspace_id, source_id)
        await audit.record(
            s,
            f"{m.KIND_PROVIDER[source.kind]}.source_removed",
            actor=user_id,
            workspace_id=workspace_id,
            target=source.external_id,
        )

    await _act(user_id, fn)
    return await get_sources(workspace_id, user_id)
