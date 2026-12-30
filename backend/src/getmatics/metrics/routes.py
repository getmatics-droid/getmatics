"""Portal API over the metrics layer (the MCP tools in milestone 5 call the same
service functions directly).

  GET /api/workspaces/{id}/metrics/summary          totals vs the previous period
  GET /api/workspaces/{id}/metrics/trend            day / week / month series
  GET /api/workspaces/{id}/metrics/breakdown/{dim}  device, country, hour, day_of_week
  GET /api/workspaces/{id}/metrics/rank/{level}     campaigns, ad groups, ads, ...
  GET /api/workspaces/{id}/metrics/insights        flags, recommendations, questions
  GET /api/workspaces/{id}/metrics/find?q=          find entities by name
  GET /api/workspaces/{id}/metrics/status           data coverage and freshness
  GET /api/workspaces/{id}/targets                  objective and targets for insights
  PUT /api/workspaces/{id}/targets                  (owners and admins)
  GET /api/workspaces/{id}/costs                    costs the owner entered, for profit
  PUT /api/workspaces/{id}/costs                    (owners, admins and managers)
  GET /api/workspaces/{id}/goals/progress           month-to-date results vs targets
  GET /api/workspaces/{id}/conversion-outcomes      conversion actions and their outcome
  PUT /api/workspaces/{id}/conversion-outcomes      (owners, admins and managers)
  GET /api/workspaces/{id}/fixes                    "Fix this week": top 3 and results
  POST /api/workspaces/{id}/fixes                   mark one done or dismiss it
  DELETE /api/workspaces/{id}/fixes/{fix_id}        put it back on the list
  GET /api/workspaces/{id}/sales                    Shopify sales, products, channels,
                                                    total ROAS with Google Ads spend
  GET /api/workspaces/{id}/website                  Google Analytics traffic and Search
                                                    Console organic search
  GET /api/metrics/dictionary                       metric definitions
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator

from getmatics import audit
from getmatics.auth.routes import current_user_id
from getmatics.billing import plans
from getmatics.db import tenant_session
from getmatics.integrations import service as integrations
from getmatics.metrics import costs, fixes, goals, sales, service, targets, web
from getmatics.metrics import insights as insights_service
from getmatics.metrics.dictionary import METRICS

router = APIRouter(prefix="/api", tags=["metrics"], dependencies=[Depends(plans.gate)])
FixesPlan = Depends(plans.require_pro('"Fix this week"'))
UserId = Annotated[uuid.UUID, Depends(current_user_id)]
Accounts = Annotated[list[str] | None, Query(alias="account")]


def _default_period(start: date | None, end: date | None) -> tuple[date, date]:
    end = end or date.today() - timedelta(days=1)
    start = start or end - timedelta(days=29)
    return start, end


async def _call(user_id, workspace_id, start, end, accounts, fn, platform=None) -> dict[str, Any]:
    """``platform``: google_ads, meta_ads or None (all ad platforms)."""
    start, end = _default_period(start, end)
    try:
        async with tenant_session(user_id) as s:
            scope = await service.resolve(
                s, workspace_id, start, end, accounts, service.parse_platform(platform)
            )
            return await fn(s, scope)
    except service.NotFound as exc:
        raise HTTPException(404, f"Not found: {exc}") from exc
    except service.BadRequest as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/metrics/dictionary")
async def dictionary() -> list[dict[str, str]]:
    return [
        {"name": m.name, "label": m.label, "unit": m.unit, "definition": m.definition}
        for m in METRICS.values()
    ]


@router.get("/workspaces/{workspace_id}/metrics/summary")
async def summary(
    workspace_id: uuid.UUID,
    user_id: UserId,
    start: date | None = None,
    end: date | None = None,
    account: Accounts = None,
    platform: str | None = None,
    compare: str = "previous",
    campaign_id: Annotated[list[int] | None, Query()] = None,
):
    if compare not in ("previous", "year"):
        raise HTTPException(422, "compare must be previous or year")
    s0, e0 = _default_period(start, end)
    prev_start, prev_end = comparison_period(s0, e0, compare)
    return await _call(
        user_id,
        workspace_id,
        s0,
        e0,
        account,
        lambda s, scope: service.compare(s, scope, prev_start, prev_end, campaign_id),
        platform=platform,
    )


def comparison_period(start: date, end: date, compare: str) -> tuple[date, date]:
    """The period before (same length) or the same dates a year earlier."""
    if compare == "year":

        def back(d: date) -> date:
            try:
                return d.replace(year=d.year - 1)
            except ValueError:  # 29 February
                return d.replace(year=d.year - 1, day=28)

        return back(start), back(end)
    days = (end - start).days + 1
    prev_end = start - timedelta(days=1)
    return prev_end - timedelta(days=days - 1), prev_end


@router.get("/workspaces/{workspace_id}/metrics/trend")
async def trend(
    workspace_id: uuid.UUID,
    user_id: UserId,
    start: date | None = None,
    end: date | None = None,
    granularity: str = "day",
    account: Accounts = None,
    platform: str | None = None,
    level: str = "campaign",
    split: str | None = None,
    campaign_id: Annotated[list[int] | None, Query()] = None,
):
    if granularity not in ("day", "week", "month"):
        raise HTTPException(422, "granularity must be day, week or month")
    if split not in (None, "campaign"):
        raise HTTPException(422, "split must be campaign")
    return await _call(
        user_id,
        workspace_id,
        start,
        end,
        account,
        lambda s, scope: service.trend(
            s,
            scope,
            granularity,  # type: ignore[arg-type]
            campaign_id,
            level=level,
            split_by_campaign=split == "campaign",
        ),
        platform=platform,
    )


@router.get("/workspaces/{workspace_id}/metrics/breakdown/{dimension}")
async def breakdown(
    workspace_id: uuid.UUID,
    dimension: str,
    user_id: UserId,
    start: date | None = None,
    end: date | None = None,
    account: Accounts = None,
    platform: str | None = None,
    campaign_id: Annotated[list[int] | None, Query()] = None,
):
    if dimension not in ("device", "country", "hour", "day_of_week", "platform"):
        raise HTTPException(404, "Unknown breakdown")
    return await _call(
        user_id,
        workspace_id,
        start,
        end,
        account,
        lambda s, scope: service.breakdown(s, scope, dimension, campaign_id),  # type: ignore[arg-type]
        platform=platform,
    )


LEVELS = {
    "campaigns": "campaign",
    "ad_groups": "ad_group",
    "ads": "ad",
    "keywords": "keyword",
    "search_terms": "search_term",
    "asset_groups": "asset_group",
    "products": "product",
}


@router.get("/workspaces/{workspace_id}/metrics/rank/{level}")
async def rank(
    workspace_id: uuid.UUID,
    level: str,
    user_id: UserId,
    start: date | None = None,
    end: date | None = None,
    account: Accounts = None,
    platform: str | None = None,
    sort_by: str = "cost",
    order: str = "desc",
    limit: int = 25,
    campaign_id: Annotated[list[int] | None, Query()] = None,
    channel: str | None = None,
    status: str | None = None,
    name_contains: str | None = None,
    min_cost: Decimal | None = None,
    zero_conversions: bool = False,
):
    if level not in LEVELS:
        raise HTTPException(404, "Unknown level")
    filters = service.Filters(
        campaign_ids=campaign_id or [],
        channel=channel,
        status=status,
        name_contains=name_contains,
        min_cost=min_cost,
        zero_conversions=zero_conversions,
    )
    return await _call(
        user_id,
        workspace_id,
        start,
        end,
        account,
        lambda s, scope: service.ranked(
            s,
            scope,
            LEVELS[level],
            filters,
            sort_by,
            order != "asc",
            limit,  # type: ignore[arg-type]
        ),
        platform=platform,
    )


@router.get("/workspaces/{workspace_id}/metrics/insights")
async def insights(
    workspace_id: uuid.UUID,
    user_id: UserId,
    start: date | None = None,
    end: date | None = None,
    account: Accounts = None,
    platform: str | None = None,
):
    out = await _call(
        user_id,
        workspace_id,
        start,
        end,
        account,
        lambda s, scope: insights_service.insights(
            s, scope, platform=service.parse_platform(platform)
        ),
        platform=platform,
    )
    full = (await plans.for_workspace(workspace_id)).full
    return out if full else insights_service.basic(out)


@router.get("/workspaces/{workspace_id}/metrics/find")
async def find(
    workspace_id: uuid.UUID,
    user_id: UserId,
    q: str,
    account: Accounts = None,
    platform: str | None = None,
):
    return await _call(
        user_id,
        workspace_id,
        None,
        None,
        account,
        lambda s, scope: service.find_entities(s, scope, q),
        platform=platform,
    )


@router.get("/workspaces/{workspace_id}/metrics/status")
async def status(
    workspace_id: uuid.UUID, user_id: UserId, account: Accounts = None, platform: str | None = None
):
    return await _call(
        user_id,
        workspace_id,
        None,
        None,
        account,
        lambda s, scope: service.data_status(s, scope),
        platform=platform,
    )


class TargetsIn(BaseModel):
    objective: targets.Objective = "not_set"
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    target_roas: Decimal | None = Field(default=None, gt=0, le=1000)
    target_cpa: Decimal | None = Field(default=None, gt=0, le=10_000_000)
    monthly_budget: Decimal | None = Field(default=None, gt=0, le=1_000_000_000)
    min_conversions: int = Field(default=targets.DEFAULT_MIN_CONVERSIONS, ge=1, le=1000)
    primary_outcome: targets.PrimaryOutcome | None = None
    target_cpl: Decimal | None = Field(default=None, gt=0, le=10_000_000)
    monthly_leads: int | None = Field(default=None, gt=0, le=10_000_000)
    monthly_conversions: int | None = Field(default=None, gt=0, le=100_000_000)
    monthly_conversion_value: Decimal | None = Field(default=None, gt=0, le=100_000_000_000)
    monthly_revenue: Decimal | None = Field(default=None, gt=0, le=100_000_000_000)
    growth_pct: Decimal | None = Field(default=None, ge=-100, le=1000)
    monthly_clicks: int | None = Field(default=None, gt=0, le=1_000_000_000)
    target_cpc: Decimal | None = Field(default=None, gt=0, le=100_000)


async def _targets_out(s, workspace_id: uuid.UUID) -> dict[str, Any]:
    out = await targets.get(s, workspace_id)
    out["can_edit"] = await integrations.can_manage(s, workspace_id)
    out["objectives"] = targets.OBJECTIVES
    out["primary_outcomes"] = targets.PRIMARY_OUTCOMES
    return out


@router.get("/workspaces/{workspace_id}/targets")
async def get_targets(workspace_id: uuid.UUID, user_id: UserId) -> dict[str, Any]:
    async with tenant_session(user_id) as s:
        if not await integrations.can_read(s, workspace_id):
            raise HTTPException(404, "Workspace not found")
        return await _targets_out(s, workspace_id)


@router.put("/workspaces/{workspace_id}/targets")
async def put_targets(workspace_id: uuid.UUID, body: TargetsIn, user_id: UserId) -> dict[str, Any]:
    if any(getattr(body, k) is not None for k in targets.MONEY_FIELDS) and not body.currency:
        raise HTTPException(422, "Give the currency of your money targets")
    async with tenant_session(user_id) as s:
        try:
            await integrations.require_manage(s, workspace_id)
        except integrations.NotFound as exc:
            raise HTTPException(404, "Workspace not found") from exc
        except integrations.Forbidden as exc:
            raise HTTPException(403, "Only owners, admins and managers can change targets") from exc
        values = body.model_dump()
        await targets.save(s, workspace_id, user_id, values)
        await audit.record(
            s,
            "targets.updated",
            actor=user_id,
            workspace_id=workspace_id,
            details={k: (str(v) if isinstance(v, Decimal) else v) for k, v in values.items()},
        )
        return await _targets_out(s, workspace_id)


class CostIn(BaseModel):
    kind: costs.Kind
    start_date: date | None = None
    amount: Decimal | None = Field(default=None, ge=0, le=1_000_000_000, decimal_places=2)
    percent: Decimal | None = Field(default=None, ge=0, le=100, decimal_places=3)

    @model_validator(mode="after")
    def _right_fields(self) -> CostIn:
        if self.kind in ("shipping", "fixed_monthly") and (
            self.amount is None or self.percent is not None
        ):
            raise ValueError("Give an amount")
        if self.kind == "average_margin" and (self.percent is None or self.amount is not None):
            raise ValueError("Give a percentage")
        if self.amount is None and self.percent is None:
            raise ValueError("Give a percentage or an amount")
        return self


class CostsIn(BaseModel):
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    items: list[CostIn] = Field(max_length=200)

    @model_validator(mode="after")
    def _one_per_date(self) -> CostsIn:
        keys = [(i.kind, i.start_date) for i in self.items]
        if len(keys) != len(set(keys)):
            raise ValueError("The same cost has two entries with the same start date")
        return self


async def _costs_out(s, workspace_id: uuid.UUID) -> dict[str, Any]:
    stores = await sales.stores(s, workspace_id)
    return {
        "items": await costs.entries(s, workspace_id),
        "store_currencies": sorted({x["currency_code"] for x in stores if x["currency_code"]}),
        "can_edit": await integrations.can_manage(s, workspace_id),
    }


@router.get("/workspaces/{workspace_id}/costs")
async def get_costs(workspace_id: uuid.UUID, user_id: UserId) -> dict[str, Any]:
    async with tenant_session(user_id) as s:
        if not await integrations.can_read(s, workspace_id):
            raise HTTPException(404, "Workspace not found")
        return await _costs_out(s, workspace_id)


@router.put("/workspaces/{workspace_id}/costs")
async def put_costs(workspace_id: uuid.UUID, body: CostsIn, user_id: UserId) -> dict[str, Any]:
    """Replaces every cost of one currency."""
    async with tenant_session(user_id) as s:
        try:
            await integrations.require_manage(s, workspace_id)
        except integrations.NotFound as exc:
            raise HTTPException(404, "Workspace not found") from exc
        except integrations.Forbidden as exc:
            raise HTTPException(403, "Only owners, admins and managers can change costs") from exc
        items = [costs.Cost(i.kind, i.start_date, i.amount, i.percent) for i in body.items]
        await costs.replace(s, workspace_id, user_id, body.currency, items)
        await audit.record(
            s,
            "costs.updated",
            actor=user_id,
            workspace_id=workspace_id,
            details={"currency": body.currency, "kinds": sorted({i.kind for i in items})},
        )
        return await _costs_out(s, workspace_id)


class FixIn(BaseModel):
    key: str = Field(min_length=1, max_length=64)
    action: Literal["done", "dismissed"]


async def _fixes(user_id, workspace_id, account, platform, change=None) -> dict[str, Any]:
    """The list, after an optional change to it (in the same transaction)."""

    async def fn(s, scope):
        chosen = service.parse_platform(platform)
        if change is not None:
            try:
                await integrations.require_manage(s, workspace_id)
            except integrations.Forbidden as exc:
                raise HTTPException(
                    403, "Only owners, admins and managers can change this list"
                ) from exc
            await change(s, scope, chosen)
        out = await fixes.listing(s, scope, platform=chosen, filtered=bool(account or chosen))
        out["can_edit"] = await integrations.can_manage(s, workspace_id)
        return out

    return await _call(user_id, workspace_id, None, None, account, fn, platform=platform)


@router.get("/workspaces/{workspace_id}/fixes", dependencies=[FixesPlan])
async def get_fixes(
    workspace_id: uuid.UUID, user_id: UserId, account: Accounts = None, platform: str | None = None
):
    return await _fixes(user_id, workspace_id, account, platform)


@router.post("/workspaces/{workspace_id}/fixes", dependencies=[FixesPlan])
async def act_on_fix(
    workspace_id: uuid.UUID,
    body: FixIn,
    user_id: UserId,
    account: Accounts = None,
    platform: str | None = None,
):
    async def change(s, scope, chosen):
        title = await fixes.act(s, scope, user_id, body.key, body.action, platform=chosen)
        if title is None:
            raise HTTPException(409, "The list has changed. Reload the page and try again.")
        await audit.record(
            s, f"fix.{body.action}", actor=user_id, workspace_id=workspace_id, target=title
        )

    return await _fixes(user_id, workspace_id, account, platform, change)


@router.delete("/workspaces/{workspace_id}/fixes/{fix_id}", dependencies=[FixesPlan])
async def restore_fix(
    workspace_id: uuid.UUID,
    fix_id: uuid.UUID,
    user_id: UserId,
    account: Accounts = None,
    platform: str | None = None,
):
    async def change(s, scope, chosen):
        title = await fixes.restore(s, workspace_id, fix_id)
        if title is None:
            raise HTTPException(404, "Not found: fix")
        await audit.record(
            s, "fix.restored", actor=user_id, workspace_id=workspace_id, target=title
        )

    return await _fixes(user_id, workspace_id, account, platform, change)


@router.get("/workspaces/{workspace_id}/goals/progress")
async def goal_progress(workspace_id: uuid.UUID, user_id: UserId, account: Accounts = None):
    return await _call(
        user_id, workspace_id, None, None, account, lambda s, scope: goals.progress(s, scope)
    )


@router.get("/workspaces/{workspace_id}/conversion-outcomes")
async def conversion_outcomes(
    workspace_id: uuid.UUID,
    user_id: UserId,
    start: date | None = None,
    end: date | None = None,
):
    async def fn(s, scope):
        out = await goals.actions(s, scope)
        out["can_edit"] = await integrations.can_manage(s, workspace_id)
        out["period"] = {"start": scope.start.isoformat(), "end": scope.end.isoformat()}
        return out

    return await _call(user_id, workspace_id, start, end, None, fn)


class OutcomeIn(BaseModel):
    account: str
    conversion_action_id: int = Field(gt=0)
    outcome: goals.Outcome


class OutcomesIn(BaseModel):
    items: list[OutcomeIn] = Field(max_length=1000)


@router.put("/workspaces/{workspace_id}/conversion-outcomes")
async def put_conversion_outcomes(workspace_id: uuid.UUID, body: OutcomesIn, user_id: UserId):
    async def fn(s, scope):
        try:
            await integrations.require_manage(s, workspace_id)
        except integrations.Forbidden as exc:
            raise HTTPException(
                403, "Only owners, admins and managers can map conversions"
            ) from exc
        try:
            await goals.save_mapping(
                s,
                scope,
                user_id,
                [(i.account, i.conversion_action_id, i.outcome) for i in body.items],
            )
        except goals.InvalidMapping as exc:
            raise HTTPException(422, str(exc)) from exc
        await audit.record(
            s,
            "goals.outcomes_updated",
            actor=user_id,
            workspace_id=workspace_id,
            details={"actions": len(body.items)},
        )
        out = await goals.actions(s, scope)
        out["can_edit"] = True
        return out

    return await _call(user_id, workspace_id, None, None, None, fn)


@router.get("/workspaces/{workspace_id}/sales")
async def sales_summary(
    workspace_id: uuid.UUID,
    user_id: UserId,
    start: date | None = None,
    end: date | None = None,
    products: int = Query(default=10, ge=1, le=50),
    compare: Literal["previous", "year"] = "previous",
):
    s0, e0 = _default_period(start, end)
    if s0 > e0 or (e0 - s0).days > 1500:
        raise HTTPException(422, "Invalid period")
    async with tenant_session(user_id) as s:
        if not await integrations.can_read(s, workspace_id):
            raise HTTPException(404, "Workspace not found")
        return await sales.summary(
            s,
            workspace_id,
            s0,
            e0,
            products_limit=products,
            previous=comparison_period(s0, e0, compare),
        )


@router.get("/workspaces/{workspace_id}/website")
async def website_summary(
    workspace_id: uuid.UUID,
    user_id: UserId,
    start: date | None = None,
    end: date | None = None,
    limit: int = Query(default=10, ge=1, le=100),
):
    s0, e0 = _default_period(start, end)
    if s0 > e0 or (e0 - s0).days > 1500:
        raise HTTPException(422, "Invalid period")
    async with tenant_session(user_id) as s:
        if not await integrations.can_read(s, workspace_id):
            raise HTTPException(404, "Workspace not found")
        return await web.summary(s, workspace_id, s0, e0, limit=limit)
