"""Billing in the portal, and Stripe's webhook.

  GET  /api/workspaces/{id}/billing             plan, prices and the subscription
  POST /api/workspaces/{id}/billing/checkout    {interval} -> the page to pay on: Stripe, or
                                                Shopify when a store is connected
  POST /api/workspaces/{id}/billing/portal      {action} -> Stripe customer portal address
  POST /api/workspaces/{id}/billing/cancel      a plan paid through Shopify
  POST /api/workspaces/{id}/billing/refresh     back from paying: read the current state
  POST /billing/stripe/webhook                  Stripe events (signed)
  GET  /r/{code}                                somebody's referral link: go and sign up

Everyone in the workspace can see its plan; owners and admins pay and cancel.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from getmatics import audit
from getmatics.auth.routes import REFERRAL_COOKIE, current_user_id
from getmatics.billing import credits, plans, service
from getmatics.billing import shopify as shopify_billing
from getmatics.billing.stripe import CURRENCY, PRICES, StripeError, StripeGateway, verify_signature
from getmatics.config import get_settings
from getmatics.db import tenant_session
from getmatics.integrations import service as integrations
from getmatics.integrations.shopify.gateway import ShopifyError, ShopifyGateway
from getmatics.integrations.shopify.routes import get_gateway as get_shopify
from getmatics.tenancy import permissions
from getmatics.tenancy.models import Organization, User, Workspace

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/workspaces/{workspace_id}/billing", tags=["billing"])
referral_router = APIRouter()
webhook_router = APIRouter(prefix="/billing/stripe", tags=["billing"])
UserId = Annotated[uuid.UUID, Depends(current_user_id)]


def get_gateway(request: Request) -> StripeGateway:
    return request.app.state.stripe


Gateway = Annotated[StripeGateway, Depends(get_gateway)]
Shopify = Annotated[ShopifyGateway, Depends(get_shopify)]


async def _billing(user_id: uuid.UUID, workspace_id: uuid.UUID) -> dict[str, Any]:
    plan = await plans.for_workspace(workspace_id)
    async with tenant_session(user_id) as s:
        role = await permissions.workspace_role(s, workspace_id)
        if role is None:
            raise HTTPException(404, "Workspace not found")
        ws = await s.get(Workspace, workspace_id)
        org = await s.get(Organization, ws.organization_id)
        manage = await integrations.is_org_admin(s, ws.organization_id)
    sub = await service.current(workspace_id) if plan.name != "off" else None
    settings = get_settings()
    on = plan.name != "off"
    offer = None
    if on and (sub is None or sub["provider"] == "shopify"):
        offer = await shopify_billing.offer(workspace_id, sub and sub["shop_domain"])
    # Where this workspace pays, or would pay if it bought Pro now.
    shopify = offer is not None or bool(sub and sub["provider"] == "shopify")
    if shopify:
        ready, test = bool(offer and offer.ready), bool(offer and offer.test)
    else:
        ready, test = settings.stripe_configured, on and not settings.stripe_livemode
    return {
        "credits": await credits.balance(workspace_id) if on else None,
        # Earned credits go to the person's own account, so only they see the link here.
        "referral": await credits.referral(user_id) if on and org.created_by == user_id else None,
        "plan": plan.out(),
        "can_manage": manage,
        "provider": "shopify" if shopify else "stripe",
        "store": offer and (offer.store.name or offer.store.shop_domain),
        "can_pay": ready and plan.name not in ("off", "included"),
        "test_mode": test,
        "currency": CURRENCY.upper(),
        "prices": {k: v / 100 for k, v in PRICES.items()},
        "subscription": sub
        and {
            "status": sub["status"],
            "interval": sub["billing_interval"],
            "period_end": sub["period_end"],
            "ends_at": sub["ends_at"],
        },
    }


@router.get("")
async def get_billing(workspace_id: uuid.UUID, user_id: UserId) -> dict[str, Any]:
    return await _billing(user_id, workspace_id)


async def _payer(
    user_id: uuid.UUID, workspace_id: uuid.UUID
) -> tuple[Workspace, Organization, User]:
    """The workspace, for an owner or admin who may pay for it."""
    plan = await plans.for_workspace(workspace_id)
    async with tenant_session(user_id) as s:
        if await permissions.workspace_role(s, workspace_id) is None:
            raise HTTPException(404, "Workspace not found")
        ws = await s.get(Workspace, workspace_id)
        if not await integrations.is_org_admin(s, ws.organization_id):
            raise HTTPException(403, "Only owners and admins can manage billing")
        org = await s.get(Organization, ws.organization_id)
        user = await s.get(User, user_id)
    if plan.name in ("off", "included"):
        raise HTTPException(409, "There is nothing to pay for this workspace")
    return ws, org, user


def _need_stripe() -> None:
    if not get_settings().stripe_configured:
        raise HTTPException(409, "There is nothing to pay for this workspace")


class CheckoutIn(BaseModel):
    interval: Literal["month", "year"]


@router.post("/checkout")
async def checkout(
    workspace_id: uuid.UUID,
    body: CheckoutIn,
    user_id: UserId,
    stripe: Gateway,
    shopify: Shopify,
) -> dict[str, str]:
    ws, org, user = await _payer(user_id, workspace_id)
    if ws.archived_at is not None:
        raise HTTPException(409, "Restore this workspace first")
    current = await service.current(workspace_id)
    if current and current["provider"] == "stripe":
        raise HTTPException(409, "This workspace already has a Pro plan")
    through_shopify = current is not None or await shopify_billing.offer(workspace_id) is not None
    if not through_shopify:
        _need_stripe()
    try:
        if through_shopify:
            old = await service.existing_customer(org.id)
            if old and get_settings().stripe_configured:
                await service.close_checkouts(stripe, ws.id, old)
            url = await shopify_billing.checkout_url(shopify, ws, body.interval)
        else:
            customer_id = await service.customer(stripe, org.id, org.name, user.email)
            url = await service.checkout_url(stripe, ws, body.interval, customer_id)
    except service.AlreadySubscribed as exc:
        raise HTTPException(409, "This workspace already has a Pro plan. Reload the page.") from exc
    except shopify_billing.NotPossible as exc:
        raise HTTPException(409, str(exc)) from exc
    except (StripeError, ShopifyError) as exc:
        raise HTTPException(502, str(exc)) from exc
    async with tenant_session(user_id) as s:
        await audit.record(
            s,
            "billing.checkout_started",
            actor=user_id,
            workspace_id=workspace_id,
            details={
                "interval": body.interval,
                "provider": "shopify" if through_shopify else "stripe",
            },
        )
    return {"url": url}


class PortalIn(BaseModel):
    # month / year: change how often to pay. card: a new card. manage: everything.
    action: Literal["manage", "cancel", "month", "year", "card"] = "manage"


@router.post("/portal")
async def portal(
    workspace_id: uuid.UUID, body: PortalIn, user_id: UserId, stripe: Gateway
) -> dict[str, str]:
    ws, org, _ = await _payer(user_id, workspace_id)
    _need_stripe()
    sub = await service.current(workspace_id)
    if sub is None or sub["provider"] != "stripe":
        raise HTTPException(409, "This workspace has no Pro plan")
    try:
        url = await service.portal_url(stripe, ws.id, org.id, sub["subscription_id"], body.action)
    except StripeError as exc:
        raise HTTPException(502, str(exc)) from exc
    return {"url": url}


@router.post("/cancel")
async def cancel(workspace_id: uuid.UUID, user_id: UserId, shopify: Shopify) -> dict[str, Any]:
    await _payer(user_id, workspace_id)
    sub = await service.current(workspace_id)
    if sub is None or sub["provider"] != "shopify":
        raise HTTPException(409, "This workspace has no plan paid through Shopify")
    try:
        await shopify_billing.cancel(shopify, sub["subscription_id"])
    except ShopifyError as exc:
        raise HTTPException(502, str(exc)) from exc
    return await _billing(user_id, workspace_id)


class RefreshIn(BaseModel):
    checkout: str | None = Field(default=None, pattern=r"^cs_[A-Za-z0-9_]{1,200}$")


@router.post("/refresh")
async def refresh(
    workspace_id: uuid.UUID,
    body: RefreshIn,
    user_id: UserId,
    stripe: Gateway,
    shopify: Shopify,
) -> dict[str, Any]:
    await _payer(user_id, workspace_id)
    try:
        await shopify_billing.refresh_workspace(shopify, workspace_id)
        sub = await service.current(workspace_id)
        if body.checkout:
            _need_stripe()
            await service.confirm_checkout(stripe, workspace_id, body.checkout)
        elif sub and sub["provider"] == "stripe":
            _need_stripe()
            await service.refresh(stripe, sub["subscription_id"])
    except (StripeError, ShopifyError) as exc:
        raise HTTPException(502, str(exc)) from exc
    return await _billing(user_id, workspace_id)


@referral_router.get("/r/{code}", include_in_schema=False)
async def referral_link(code: str) -> RedirectResponse:
    response = RedirectResponse("/signup/", status_code=302)
    if get_settings().billing_active and credits.CODE_RE.match(code):
        response.set_cookie(
            REFERRAL_COOKIE,
            code,
            max_age=30 * 24 * 3600,
            httponly=True,
            secure=get_settings().secure_cookies,
            samesite="lax",
            path="/",
        )
    return response


@webhook_router.post("/webhook")
async def webhook(request: Request, stripe: Gateway) -> dict[str, bool]:
    """Stripe repeats an event until it gets a 2xx, so a failure here is retried."""
    settings = get_settings()
    body = await request.body()
    if not verify_signature(
        body,
        request.headers.get("Stripe-Signature", ""),
        settings.stripe_webhook_secret.get_secret_value().strip(),
    ):
        raise HTTPException(400, "Invalid signature")
    event = json.loads(body)
    obj = (event.get("data") or {}).get("object") or {}
    kind = event.get("type", "")
    subscription_id = None
    if kind == "checkout.session.completed":
        subscription_id = obj.get("subscription")
    elif kind.startswith("customer.subscription."):
        subscription_id = obj.get("id")
    # Test events must not reach the live app, nor the other way round.
    if subscription_id and event.get("livemode") == settings.stripe_livemode:
        try:
            await service.refresh(stripe, subscription_id)
        except StripeError as exc:
            raise HTTPException(503, "Could not read the subscription, try again") from exc
    log.info(
        "stripe event", extra={"type": kind, "event": event.get("id"), "at": datetime.now(UTC)}
    )
    return {"received": True}
