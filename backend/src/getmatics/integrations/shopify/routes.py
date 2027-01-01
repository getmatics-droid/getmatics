"""Shopify connection endpoints.

Browser redirects (not JSON):
  GET /integrations/shopify/connect?workspace_id=...&shop=...   start Shopify OAuth
  GET /integrations/shopify/callback                             Shopify returns here
  GET /integrations/shopify/install?shop=...&hmac=...            the app's "App URL":
      where Shopify sends someone who opened the store's install link. Sends them to
      the portal to pick a workspace, which then calls /connect.

Portal API (JSON):
  GET    /api/workspaces/{id}/shopify                        stores and their sync state
  PUT    /api/workspaces/{id}/shopify/stores/{store_id}      history depth
  POST   /api/workspaces/{id}/shopify/stores/{store_id}/sync fetch changes now
  DELETE /api/workspaces/{id}/shopify/stores/{store_id}      disconnect (?delete_data=true)
"""

from __future__ import annotations

import logging
import secrets
import uuid
from datetime import date, datetime
from typing import Annotated, Literal
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from getmatics import audit
from getmatics.auth import tokens
from getmatics.auth.routes import current_user_id
from getmatics.billing import service as billing
from getmatics.billing import shopify as shopify_billing
from getmatics.config import get_settings
from getmatics.db import tenant_session
from getmatics.integrations import crypto
from getmatics.integrations import service as gservice
from getmatics.integrations.models import MAX_HISTORY_MONTHS
from getmatics.integrations.shopify import service
from getmatics.integrations.shopify.gateway import (
    ShopifyError,
    ShopifyGateway,
    app_for,
    normalize_shop,
    parse_store_apps,
    verify_hmac,
)
from getmatics.tenancy import permissions

log = logging.getLogger(__name__)

STATE_COOKIE = "gm_shopify_state"
STATE_MAX_AGE = 600

UserId = Annotated[uuid.UUID, Depends(current_user_id)]

oauth_router = APIRouter(prefix="/integrations/shopify", tags=["shopify"])
api_router = APIRouter(prefix="/api/workspaces/{workspace_id}/shopify", tags=["shopify"])


def get_gateway(request: Request) -> ShopifyGateway:
    return request.app.state.shopify


Gateway = Annotated[ShopifyGateway, Depends(get_gateway)]


def _page(workspace_id: uuid.UUID | str, setup: bool = False, **params: str) -> str:
    """Back to Integrations, or, when connecting during onboarding, back to the setup
    flow: the store step again after an error, the Google Ads step after success."""
    if setup:
        step = "store" if "shopify_error" in params else "google"
        return "/app/workspace/?" + urlencode({"id": str(workspace_id), "setup": step, **params})
    return "/app/workspace/?" + urlencode({"id": str(workspace_id), "tab": "data", **params})


# --- OAuth redirects -------------------------------------------------------


@oauth_router.get("/connect")
async def connect(
    workspace_id: uuid.UUID, shop: str, user_id: UserId, gateway: Gateway, setup: bool = False
):
    settings = get_settings()
    try:
        async with tenant_session(user_id) as session:
            await gservice.require_manage(session, workspace_id)
    except gservice.NotFound as exc:
        raise HTTPException(404, "Workspace not found") from exc
    except gservice.Forbidden as exc:
        raise HTTPException(403, "Only owners, admins and managers can connect a store") from exc

    domain = normalize_shop(shop)
    if domain is None:
        return RedirectResponse(
            _page(workspace_id, setup, shopify_error="address"), status_code=302
        )
    keys = app_for(settings, domain) if not settings.shopify_missing_settings else None
    if keys is None:
        return RedirectResponse(
            _page(workspace_id, setup, shopify_error="not_set_up", shop=domain), status_code=302
        )
    nonce = secrets.token_urlsafe(24)
    state = tokens.sign(
        {
            "n": nonce,
            "ws": str(workspace_id),
            "uid": str(user_id),
            "shop": domain,
            "cid": keys.client_id,
            "setup": setup,
        },
        STATE_MAX_AGE,
        "shopify",
    )
    response = RedirectResponse(gateway.authorization_url(domain, keys, nonce), status_code=302)
    response.set_cookie(
        STATE_COOKIE,
        state,
        max_age=STATE_MAX_AGE,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
        path="/integrations/shopify",
    )
    return response


@oauth_router.get("/install")
async def install(request: Request, shop: str | None = None):
    """Opened by Shopify after someone uses the store's install link."""
    domain = normalize_shop(shop or "")
    keys = app_for(get_settings(), domain) if domain else None
    params = {k: v for k, v in request.query_params.items()}
    if domain is None or keys is None or not verify_hmac(params, keys.client_secret):
        raise HTTPException(400, "This Shopify link is invalid or the store is not set up.")
    target = "/app/shopify/?" + urlencode({"shop": domain})
    if tokens.verify(request.cookies.get("gm_session"), "session") is None:
        return RedirectResponse("/auth/login?next=" + quote(target, safe=""), status_code=302)
    return RedirectResponse(target, status_code=302)


@oauth_router.get("/callback")
async def callback(
    request: Request,
    user_id: UserId,
    gateway: Gateway,
    code: str | None = None,
    state: str | None = None,
    shop: str | None = None,
    gm_shopify_state: Annotated[str | None, Cookie()] = None,
):
    stored = tokens.verify(gm_shopify_state, "shopify")
    if (
        not stored
        or not state
        or not secrets.compare_digest(stored["n"], state)
        or stored.get("uid") != str(user_id)
    ):
        raise HTTPException(400, "The Shopify link expired or is invalid. Please try again.")
    workspace_id = uuid.UUID(stored["ws"])
    domain = stored["shop"]

    def done(**params: str) -> RedirectResponse:
        response = RedirectResponse(
            _page(workspace_id, bool(stored.get("setup")), **params), status_code=302
        )
        response.delete_cookie(STATE_COOKIE, path="/integrations/shopify")
        return response

    if not code:
        return done(shopify_error="cancelled")
    keys = app_for(get_settings(), domain)
    params = {k: v for k, v in request.query_params.items()}
    if (
        keys is None
        or keys.client_id != stored.get("cid")
        or normalize_shop(shop or "") != domain
        or not verify_hmac(params, keys.client_secret)
    ):
        return done(shopify_error="failed")
    try:
        token = await gateway.exchange_code(domain, keys, code)
    except ShopifyError:
        return done(shopify_error="failed")
    if not service.REQUIRED_SCOPES <= token.scopes:
        return done(shopify_error="scope")
    try:
        async with tenant_session(user_id) as session:
            await service.save_grant(session, user_id, workspace_id, domain, keys.client_id, token)
            await audit.record(
                session,
                "shopify.connected",
                actor=user_id,
                workspace_id=workspace_id,
                target=domain,
            )
    except service.InOtherWorkspace as exc:
        return done(shopify_error="other_workspace", other=exc.workspace_name)
    except (gservice.NotFound, gservice.Forbidden):
        return done(shopify_error="forbidden")
    except crypto.CredentialKeyError:
        log.exception("credential encryption failed")
        return done(shopify_error="failed")
    log.info("shopify connected", extra={"workspace_id": str(workspace_id)})
    return done(shopify="connected")


# --- Portal API --------------------------------------------------------------


class StoreOut(BaseModel):
    id: uuid.UUID
    shop_domain: str
    name: str | None
    currency_code: str | None
    time_zone: str | None
    status: Literal["connected", "needs_reconnect", "error", "disconnected"]
    sync_state: str
    last_error: str | None
    connected_at: datetime | None
    history_months: int
    history_done: bool
    history_from: date | None
    orders_synced_at: datetime | None
    products_synced_at: datetime | None
    orders: int
    # Orders imported but not counted in sales figures (cancelled, and test orders
    # unless include_test_orders is on).
    excluded_orders: int
    test_orders: int
    include_test_orders: bool
    first_order: date | None
    last_order: date | None
    products: int
    variants: int
    variants_with_cost: int
    customers_count: int | None


class ShopifyOut(BaseModel):
    workspace_id: uuid.UUID
    configured: bool
    missing_settings: list[str]
    can_manage: bool
    can_delete_data: bool
    max_history_months: int = MAX_HISTORY_MONTHS
    stores: list[StoreOut]


class StoreUpdate(BaseModel):
    history_months: int | None = Field(default=None, ge=1, le=MAX_HISTORY_MONTHS)
    include_test_orders: bool | None = None


def _out(v: service.StoreView, internal: bool) -> StoreOut:
    s = v.store
    return StoreOut(
        id=s.id,
        shop_domain=s.shop_domain if internal else (s.name or "Shopify store"),
        name=s.name,
        currency_code=s.currency_code,
        time_zone=s.time_zone,
        status=v.status.value,
        sync_state=v.sync_state,
        last_error=(v.connection_error or s.last_error) if internal else None,
        connected_at=v.connected_at,
        history_months=s.history_months,
        history_done=s.history_done,
        history_from=s.history_from,
        orders_synced_at=s.orders_synced_at,
        products_synced_at=s.products_synced_at,
        orders=v.orders,
        excluded_orders=v.excluded_orders,
        test_orders=v.test_orders,
        include_test_orders=s.include_test_orders,
        first_order=v.first_order,
        last_order=v.last_order,
        products=v.products,
        variants=v.variants,
        variants_with_cost=v.variants_with_cost,
        customers_count=s.customers_count,
    )


@api_router.get("", response_model=ShopifyOut)
async def get_shopify(workspace_id: uuid.UUID, user_id: UserId):
    settings = get_settings()
    async with tenant_session(user_id) as session:
        if not await gservice.can_read(session, workspace_id):
            raise HTTPException(404, "Workspace not found")
        manage = await gservice.can_manage(session, workspace_id)
        role = await permissions.workspace_role(session, workspace_id)
        org = await gservice.organization_of(session, workspace_id)
        admin = await gservice.is_org_admin(session, org)
        views = await service.list_stores(session, workspace_id)
    internal = permissions.can(role, "view_integrations")
    return ShopifyOut(
        workspace_id=workspace_id,
        configured=settings.shopify_configured,
        missing_settings=settings.shopify_missing_settings,
        can_manage=manage,
        can_delete_data=admin,
        stores=[_out(v, internal) for v in views],
    )


async def _act(user_id: uuid.UUID, workspace_id: uuid.UUID, fn):
    try:
        async with tenant_session(user_id) as session:
            return await fn(session)
    except gservice.NotFound as exc:
        raise HTTPException(404, "Not found") from exc
    except gservice.Forbidden as exc:
        raise HTTPException(403, str(exc)) from exc


@api_router.put("/stores/{store_id}", response_model=ShopifyOut)
async def update_store(
    workspace_id: uuid.UUID, store_id: uuid.UUID, body: StoreUpdate, user_id: UserId
):
    async def fn(session):
        await service.update_store(
            session, workspace_id, store_id, body.history_months, body.include_test_orders
        )
        await audit.record(
            session,
            "shopify.updated",
            actor=user_id,
            workspace_id=workspace_id,
            target=str(store_id),
            details=body.model_dump(exclude_none=True),
        )

    await _act(user_id, workspace_id, fn)
    return await get_shopify(workspace_id, user_id)


@api_router.post("/stores/{store_id}/sync", response_model=ShopifyOut)
async def sync_now(workspace_id: uuid.UUID, store_id: uuid.UUID, user_id: UserId):
    async def fn(session):
        await service.request_sync(session, workspace_id, store_id)
        await audit.record(
            session,
            "sync.requested",
            actor=user_id,
            workspace_id=workspace_id,
            target=str(store_id),
        )

    await _act(user_id, workspace_id, fn)
    return await get_shopify(workspace_id, user_id)


@api_router.delete("/stores/{store_id}", response_model=ShopifyOut)
async def disconnect(
    workspace_id: uuid.UUID, store_id: uuid.UUID, user_id: UserId, delete_data: bool = False
):
    async def fn(session):
        store = await service.get_store(session, workspace_id, store_id)
        plan = await billing.current(workspace_id)
        if plan and plan["shop_domain"] == store.shop_domain and plan["ends_at"] is None:
            # Without the connection the plan could not be cancelled any more.
            raise HTTPException(
                409,
                "getmatics Pro is paid through this store. Cancel the plan under Settings > "
                "Billing & Plan first, then disconnect.",
            )
        store = await service.disconnect(session, workspace_id, store_id, delete_data)
        await audit.record(
            session,
            "shopify.data_deleted" if delete_data else "shopify.disconnected",
            actor=user_id,
            workspace_id=workspace_id,
            target=store.shop_domain,
        )

    await _act(user_id, workspace_id, fn)
    return await get_shopify(workspace_id, user_id)


# --- Webhooks (privacy compliance + uninstall) ---------------------------------
# Subscribed in the app's configuration in the Shopify Dev Dashboard. Shopify signs
# each body with the app's client secret (X-Shopify-Hmac-Sha256, base64).

webhook_router = APIRouter(prefix="/integrations/shopify", tags=["shopify"])


@webhook_router.post("/webhooks")
async def webhooks(request: Request, gateway: Gateway):
    """Uninstall, plans paid through Shopify, and mandatory privacy compliance webhooks
    (customers/data_request, customers/redact, shop/redact). Shopify signs the raw body
    with the app's client secret; a missing or wrong signature gets 401, as it requires."""
    import base64
    import hashlib
    import hmac as _hmac
    import json

    body = await request.body()
    given = request.headers.get("X-Shopify-Hmac-Sha256", "")
    topic = request.headers.get("X-Shopify-Topic", "")
    domain = normalize_shop(request.headers.get("X-Shopify-Shop-Domain", ""))
    settings = get_settings()
    # The store's own app first, then every configured app (Shopify's automated
    # review checks may use a shop this server has never seen).
    secrets_to_try: list[str] = []
    own = app_for(settings, domain) if domain else None
    if own:
        secrets_to_try.append(own.client_secret)
    if settings.shopify_client_secret.get_secret_value():
        secrets_to_try.append(settings.shopify_client_secret.get_secret_value())
    secrets_to_try += [
        k.client_secret
        for k in parse_store_apps(settings.shopify_store_apps.get_secret_value()).values()
    ]
    ok = bool(given) and any(
        _hmac.compare_digest(
            base64.b64encode(_hmac.new(s.encode(), body, hashlib.sha256).digest()).decode(), given
        )
        for s in dict.fromkeys(secrets_to_try)
    )
    if not ok:
        raise HTTPException(401, "Invalid signature")
    try:
        payload = json.loads(body or b"{}")
    except ValueError:
        payload = {}
    if domain:
        payload = payload if isinstance(payload, dict) else {}
        try:
            await shopify_billing.handle_webhook(gateway, topic, domain, payload)
        except ShopifyError as exc:  # Shopify sends the webhook again
            raise HTTPException(503, "Could not read the plan, try again") from exc
        await service.handle_webhook(topic, domain, payload)
    return {"ok": True}
