"""Which plan each workspace is on, and what that plan includes.

  off       billing is not switched on for this account: everything works
  included  everything works without paying: accounts in BILLING_EXEMPT, and workspaces
            with a Shopify store while they cannot pay through Shopify yet
  pro       paid, per workspace: everything works
  free      one workspace per account, with every data source: the last FREE_DAYS days,
            basic insights and a few credits a week for in-app questions. No ChatGPT or Claude, no
            report downloads or client reports, no "Fix this week"
  locked    any other workspace without Pro: data is kept, but nothing is shown, synced
            or answered until it is on Pro

An account is the person who created the organization. The free workspace is counted per
account, so creating more workspaces or organizations gives no second one. There is no
trial. Nothing about plans is stored: they follow from the subscriptions table.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import Depends, HTTPException, Request
from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.auth.routes import current_user_id
from getmatics.billing.models import subscriptions
from getmatics.config import get_settings
from getmatics.db import system_session, tenant_session
from getmatics.integrations.models import Integration, IntegrationStatus
from getmatics.integrations.shopify.models import ShopifyStore
from getmatics.tenancy import permissions
from getmatics.tenancy.models import Organization, User, Workspace

PlanName = Literal["off", "included", "pro", "free", "locked"]
FREE_DAYS = 30
# Stripe statuses that keep Pro. past_due: a payment failed and Stripe is retrying it.
PAID_STATUSES = ("active", "trialing", "past_due")

LOCKED = "This workspace needs the Pro plan. Its data is kept. See Settings > Billing & Plan."
HISTORY = f"The Free plan shows the last {FREE_DAYS} days. Older data is part of the Pro plan."


@dataclass(frozen=True)
class Plan:
    name: PlanName

    @property
    def full(self) -> bool:
        return self.name not in ("free", "locked")

    @property
    def locked(self) -> bool:
        return self.name == "locked"

    def out(self) -> dict[str, Any]:
        return {"name": self.name, "full": self.full}


OFF = Plan("off")


@dataclass(frozen=True)
class Row:
    """One workspace, with what decides its plan."""

    id: uuid.UUID
    account: uuid.UUID  # the user who created its organization
    email: str
    created_at: datetime
    archived: bool = False
    paid: bool = False
    store: bool = False  # has a Shopify store, so Pro is bought through Shopify


def decide(rows: Iterable[Row], today: date | None = None) -> dict[uuid.UUID, Plan]:
    """Plans for every workspace of the accounts in ``rows`` (give all of them)."""
    s = get_settings()
    today = today or datetime.now(UTC).date()
    out: dict[uuid.UUID, Plan] = {}
    free_used: set[uuid.UUID] = set()
    for r in sorted(rows, key=lambda r: (r.created_at, r.id)):
        if not s.billing_on_for(r.email, today):
            out[r.id] = OFF
            continue
        if r.paid:
            out[r.id] = Plan("pro")
        elif s.billing_exempt_for(r.email):
            out[r.id] = Plan("included")
        elif r.store and not s.shopify_billing_for(r.email):
            out[r.id] = Plan("included")
        elif r.archived:
            out[r.id] = Plan("free")  # hidden and not syncing; leaves the free one unused
        elif r.account not in free_used:
            free_used.add(r.account)
            out[r.id] = Plan("free")
        else:
            out[r.id] = Plan("locked")
    return out


def counts() -> Any:
    """SQL: whether a subscription row counts, in a query that has the account's ``User``.
    Test payments never count for customers. A cancelled Shopify plan has no event when the
    paid time ends, so the date decides."""
    s = get_settings()
    c = subscriptions.c
    testers = [e.strip().lower() for e in s.shopify_billing_test.split(",") if e.strip()]
    return or_(
        and_(c.provider == "stripe", c.livemode.is_(s.stripe_livemode)),
        and_(
            c.provider == "shopify",
            or_(c.livemode, func.lower(User.email).in_(testers)),
            or_(c.ends_at.is_(None), c.ends_at > func.now()),
        ),
    )


def through_shopify() -> Any:
    """SQL: whether a store (joined to its Integration) came through our public Shopify
    app. Stores with their own single-store app are outside the App Store and its rules."""
    return and_(
        ShopifyStore.client_id == get_settings().shopify_client_id,
        Integration.status != IntegrationStatus.DISCONNECTED,
    )


async def states(
    session: AsyncSession, workspace_ids: Iterable[uuid.UUID] | None = None
) -> dict[uuid.UUID, Plan]:
    """Plans by workspace id (all workspaces without ids). Needs a system session.
    Empty while billing is off everywhere: read it with ``.get(id, OFF)``."""
    if not get_settings().billing_active:
        return {}
    sub = subscriptions.c
    paid = (
        exists()
        .where(sub.workspace_id == Workspace.id, counts(), sub.status.in_(PAID_STATUSES))
        .correlate(Workspace, User)
    )
    store = (
        exists()
        .where(
            ShopifyStore.workspace_id == Workspace.id,
            Integration.id == ShopifyStore.integration_id,
            through_shopify(),
        )
        .correlate(Workspace)
    )
    stmt = (
        select(
            Workspace.id,
            Organization.created_by,
            User.email,
            Workspace.created_at,
            Workspace.archived_at.is_not(None),
            paid,
            store,
        )
        .join(Organization, Organization.id == Workspace.organization_id)
        .join(User, User.id == Organization.created_by)
    )
    if workspace_ids is not None:
        accounts = (
            select(Organization.created_by)
            .join(Workspace, Workspace.organization_id == Organization.id)
            .where(Workspace.id.in_(list(workspace_ids)))
        )
        stmt = stmt.where(Organization.created_by.in_(accounts))
    return decide([Row(*r) for r in (await session.execute(stmt)).all()])


async def for_workspaces(ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, Plan]:
    """For requests. Call it before opening the request's own session, not inside it."""
    if not get_settings().billing_active:
        return {}
    async with system_session() as s:
        return await states(s, ids)


async def for_workspace(workspace_id: uuid.UUID) -> Plan:
    # Unknown ids get full access here; the route itself then answers 404.
    return (await for_workspaces([workspace_id])).get(workspace_id, OFF)


async def is_full(session: AsyncSession, workspace_id: uuid.UUID) -> bool:
    """Whether the workspace has every feature. Needs a system session."""
    return (await states(session, [workspace_id])).get(workspace_id, OFF).full


async def unlocked(session: AsyncSession, items: list, workspace_id=lambda i: i.workspace_id):
    """``items`` without those of locked workspaces (syncing). Needs a system session."""
    if not items:
        return items
    plans = await states(session, {workspace_id(i) for i in items})
    return [i for i in items if not plans.get(workspace_id(i), OFF).locked]


async def _refuse(user_id: uuid.UUID, workspace_id: uuid.UUID, message: str) -> None:
    """402, but only to people who may see the workspace."""
    async with tenant_session(user_id) as s:
        if await permissions.workspace_role(s, workspace_id) is None:
            raise HTTPException(404, "Workspace not found")
    raise HTTPException(402, message)


UserId = Annotated[uuid.UUID, Depends(current_user_id)]


def too_old(plan: Plan, start: date | None, end: date | None = None) -> bool:
    """Whether the period goes further back than the plan shows. One extra day, because
    "today" depends on the account's time zone."""
    if plan.full:
        return False
    first = start or (end and end - timedelta(days=FREE_DAYS - 1))
    today = datetime.now(UTC).date()
    return first is not None and first < today - timedelta(days=FREE_DAYS + 1)


async def check(user_id: uuid.UUID, workspace_id: uuid.UUID, start=None, end=None) -> Plan:
    """Refuses locked workspaces, and periods older than the plan shows."""
    plan = await for_workspace(workspace_id)
    if plan.locked:
        await _refuse(user_id, workspace_id, LOCKED)
    if too_old(plan, start, end):
        await _refuse(user_id, workspace_id, HISTORY)
    return plan


def _day(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None  # the route itself refuses it


async def gate(request: Request, user_id: UserId) -> None:
    """Router dependency for a workspace's figures; reads ?start and ?end."""
    workspace_id = request.path_params.get("workspace_id")
    try:
        workspace_id = uuid.UUID(str(workspace_id))
    except ValueError:
        return  # not about a workspace, or a bad id the route refuses
    q = request.query_params
    await check(user_id, workspace_id, _day(q.get("start")), _day(q.get("end")))


def require_pro(feature: str):
    """Route dependency for what Free does not include, e.g. "Downloading reports"."""

    async def dependency(user_id: UserId, workspace_id: uuid.UUID) -> None:
        plan = await for_workspace(workspace_id)
        if not plan.full:
            message = LOCKED if plan.locked else f"{feature} is part of the Pro plan."
            await _refuse(user_id, workspace_id, message)

    return dependency
