"""Portal API over the metrics layer (the MCP tools in milestone 5 call the same
service functions directly).

  GET /api/workspaces/{id}/metrics/summary          totals vs the previous period
  GET /api/workspaces/{id}/metrics/trend            day / week / month series
  GET /api/workspaces/{id}/metrics/breakdown/{dim}  device, country, hour, day_of_week
  GET /api/workspaces/{id}/metrics/rank/{level}     campaigns, ad groups, ads, ...
  GET /api/workspaces/{id}/metrics/insights        flags, recommendations, questions
  GET /api/workspaces/{id}/metrics/find?q=          find entities by name
  GET /api/workspaces/{id}/metrics/status           data coverage and freshness
  GET /api/metrics/dictionary                       metric definitions
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query

from getmatics.auth.routes import current_user_id
from getmatics.db import tenant_session
from getmatics.metrics import insights as insights_service
from getmatics.metrics import service
from getmatics.metrics.dictionary import METRICS

router = APIRouter(prefix="/api", tags=["metrics"])
UserId = Annotated[uuid.UUID, Depends(current_user_id)]
Accounts = Annotated[list[str] | None, Query(alias="account")]


def _default_period(start: date | None, end: date | None) -> tuple[date, date]:
    end = end or date.today() - timedelta(days=1)
    start = start or end - timedelta(days=29)
    return start, end


async def _call(user_id, workspace_id, start, end, accounts, fn) -> dict[str, Any]:
    start, end = _default_period(start, end)
    try:
        async with tenant_session(user_id) as s:
            scope = await service.resolve(s, workspace_id, start, end, accounts)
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
):
    s0, e0 = _default_period(start, end)
    days = (e0 - s0).days + 1
    prev_end = s0 - timedelta(days=1)
    prev_start = prev_end - timedelta(days=days - 1)
    return await _call(
        user_id,
        workspace_id,
        s0,
        e0,
        account,
        lambda s, scope: service.compare(s, scope, prev_start, prev_end),
    )


@router.get("/workspaces/{workspace_id}/metrics/trend")
async def trend(
    workspace_id: uuid.UUID,
    user_id: UserId,
    start: date | None = None,
    end: date | None = None,
    granularity: str = "day",
    account: Accounts = None,
):
    if granularity not in ("day", "week", "month"):
        raise HTTPException(422, "granularity must be day, week or month")
    return await _call(
        user_id,
        workspace_id,
        start,
        end,
        account,
        lambda s, scope: service.trend(s, scope, granularity),  # type: ignore[arg-type]
    )


@router.get("/workspaces/{workspace_id}/metrics/breakdown/{dimension}")
async def breakdown(
    workspace_id: uuid.UUID,
    dimension: str,
    user_id: UserId,
    start: date | None = None,
    end: date | None = None,
    account: Accounts = None,
):
    if dimension not in ("device", "country", "hour", "day_of_week"):
        raise HTTPException(404, "Unknown breakdown")
    return await _call(
        user_id,
        workspace_id,
        start,
        end,
        account,
        lambda s, scope: service.breakdown(s, scope, dimension),  # type: ignore[arg-type]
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
    )


@router.get("/workspaces/{workspace_id}/metrics/insights")
async def insights(
    workspace_id: uuid.UUID,
    user_id: UserId,
    start: date | None = None,
    end: date | None = None,
    account: Accounts = None,
):
    return await _call(
        user_id,
        workspace_id,
        start,
        end,
        account,
        lambda s, scope: insights_service.insights(s, scope),
    )


@router.get("/workspaces/{workspace_id}/metrics/find")
async def find(workspace_id: uuid.UUID, user_id: UserId, q: str, account: Accounts = None):
    return await _call(
        user_id,
        workspace_id,
        None,
        None,
        account,
        lambda s, scope: service.find_entities(s, scope, q),
    )


@router.get("/workspaces/{workspace_id}/metrics/status")
async def status(workspace_id: uuid.UUID, user_id: UserId, account: Accounts = None):
    return await _call(
        user_id,
        workspace_id,
        None,
        None,
        account,
        lambda s, scope: service.data_status(s, scope),
    )
