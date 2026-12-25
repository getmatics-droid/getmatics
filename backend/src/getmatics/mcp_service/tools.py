"""MCP tools: read-only questions about one workspace's Google Ads and Meta Ads
(Facebook and Instagram) performance, Shopify
sales, website traffic (Google Analytics 4) and organic search (Search Console).

Every tool calls the shared metrics layer (getmatics.metrics.service) directly, the
same functions the portal uses, so ChatGPT and the portal always show the same
figures. The workspace comes from the OAuth grant (chosen on the consent screen),
never from a tool argument, and queries run in the user's tenant session, so Row
Level Security applies as it does in the portal.

Answers leave out internal ids (workspace and connection ids); ad platform ids
(account, campaign, ad group or ad set) stay because follow-up questions use them.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi.encoders import jsonable_encoder
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.db import tenant_session
from getmatics.integrations import service as integrations_service
from getmatics.metrics import goals, sales, service, web
from getmatics.metrics import insights as insights_service
from getmatics.metrics.dictionary import METRICS, SORTABLE
from getmatics.oauth import SCOPE
from getmatics.sync import dates

log = logging.getLogger(__name__)

MAX_ROWS = 100
SECURITY = {"securitySchemes": [{"type": "oauth2", "scopes": [SCOPE]}]}

StartDate = Annotated[
    date | None,
    Field(
        description="First day (YYYY-MM-DD), in the ad account's time zone. "
        "Default: 30 days before end_date."
    ),
]
EndDate = Annotated[
    date | None,
    Field(description="Last day (YYYY-MM-DD), inclusive. Default: yesterday."),
]
AdPlatform = Annotated[
    Literal["all", "google_ads", "meta_ads"],
    Field(
        description="Which ad platform: google_ads, meta_ads (Facebook and Instagram ads) "
        "or all (default). Compare platforms by asking for each one."
    ),
]
Accounts = Annotated[
    list[str] | None,
    Field(
        description="Ad account ids to limit the answer to: Google Ads ids like "
        "123-456-7890, Meta ad account ids (digits, with or without act_). "
        "Default: every account in the workspace."
    ),
]
CampaignIds = Annotated[
    list[int] | None,
    Field(description="Only these campaign ids (from another answer). Default: all campaigns."),
]
SortBy = Annotated[str, Field(description=f"Metric to sort by: {', '.join(SORTABLE)}.")]


def _read_only(title: str) -> ToolAnnotations:
    return ToolAnnotations(
        title=title,
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    )


def _grant() -> tuple[uuid.UUID, uuid.UUID]:
    token = get_access_token()
    claims = (token.claims or {}) if token else {}
    if not token or "workspace_id" not in claims or not token.subject:
        raise ToolError("Not signed in. Reconnect getmatics.")
    return uuid.UUID(token.subject), uuid.UUID(claims["workspace_id"])


def _period(start: date | None, end: date | None) -> tuple[date, date]:
    end = end or date.today() - timedelta(days=1)
    start = start or end - timedelta(days=29)
    if (end - start).days > 366 * 4:
        raise ToolError("Ask for at most four years at a time.")
    return start, end


def _clean(result: dict[str, Any]) -> dict[str, Any]:
    out = jsonable_encoder(result)
    workspace = out.get("workspace")
    if isinstance(workspace, dict):
        out["workspace"] = {"name": workspace.get("name")}
    return out


async def _run(
    tool: str,
    start: date | None,
    end: date | None,
    accounts: list[str] | None,
    fn: Callable[[AsyncSession, service.Scope], Awaitable[dict[str, Any]]],
    platform: str = "all",
) -> dict[str, Any]:
    user_id, workspace_id = _grant()
    s0, e0 = _period(start, end)
    began = time.monotonic()
    try:
        async with tenant_session(user_id) as s:
            chosen = service.parse_platform(platform)
            scope = await service.resolve(s, workspace_id, s0, e0, accounts, chosen)
            if not scope.accounts:
                name = {"google_ads": "Google Ads", "meta_ads": "Meta Ads"}.get(
                    chosen or "", "Google Ads or Meta Ads"
                )
                raise ToolError(
                    f"No {name} accounts are selected in this workspace yet. "
                    f"Connect {name} and pick accounts in getmatics first."
                )
            result = await fn(s, scope)
    except service.NotFound as exc:
        raise ToolError(f"Not found: {exc}. Check the account id.") from exc
    except service.BadRequest as exc:
        raise ToolError(str(exc)) from exc
    log.info(
        "mcp tool call",
        extra={"tool": tool, "ms": round((time.monotonic() - began) * 1000)},
    )
    return _clean(result)


async def _run_store(
    tool: str,
    start: date | None,
    end: date | None,
    fn: Callable[[AsyncSession, uuid.UUID, date, date], Awaitable[dict[str, Any]]],
) -> dict[str, Any]:
    """Store (Shopify) tools: no Google Ads account needed."""
    user_id, workspace_id = _grant()
    s0, e0 = _period(start, end)
    began = time.monotonic()
    async with tenant_session(user_id) as s:
        if not await integrations_service.can_read(s, workspace_id):
            raise ToolError("This workspace is not available any more. Reconnect getmatics.")
        if not await sales.stores(s, workspace_id):
            raise ToolError(
                "No Shopify store is connected to this workspace. Connect it in getmatics "
                "(Integrations) to answer questions about sales, orders and customers."
            )
        result = await fn(s, workspace_id, s0, e0)
    log.info(
        "mcp tool call",
        extra={"tool": tool, "ms": round((time.monotonic() - began) * 1000)},
    )
    return _clean(result)


async def _run_web(
    tool: str,
    kind: str,
    start: date | None,
    end: date | None,
    fn: Callable[[AsyncSession, uuid.UUID, date, date], Awaitable[dict[str, Any]]],
) -> dict[str, Any]:
    """Website tools: need a Google Analytics property (ga4) or Search Console site
    (gsc) in the workspace, not a Google Ads account."""
    user_id, workspace_id = _grant()
    s0, e0 = _period(start, end)
    began = time.monotonic()
    async with tenant_session(user_id) as s:
        if not await integrations_service.can_read(s, workspace_id):
            raise ToolError("This workspace is not available any more. Reconnect getmatics.")
        if not await web.sources(s, workspace_id, kind):
            name = "Google Analytics 4 property" if kind == "ga4" else "Search Console site"
            raise ToolError(
                f"No {name} is connected to this workspace. Add one in getmatics "
                "(Integrations) to answer questions about it."
            )
        result = await fn(s, workspace_id, s0, e0)
    log.info(
        "mcp tool call",
        extra={"tool": tool, "ms": round((time.monotonic() - began) * 1000)},
    )
    return _clean(result)


def register(mcp: MCPServer) -> None:
    @mcp.tool(
        name="get_account_overview",
        description=(
            "List the ad accounts (Google Ads and Meta Ads, each with its platform) in the "
            "connected workspace with currency, time zone, today's date in that time zone, "
            "which dates have data, and when data was last synced. Use first when unsure "
            "which accounts, platforms or dates are available."
        ),
        title="Get account overview",
        annotations=_read_only("Get account overview"),
        meta=SECURITY,
    )
    async def get_account_overview(platform: AdPlatform = "all") -> dict[str, Any]:
        async def fn(s: AsyncSession, scope: service.Scope) -> dict[str, Any]:
            out = await service.data_status(s, scope)
            for row in out["results"]:
                row["today"] = dates.account_today(row["time_zone"])
            return out

        return await _run("get_account_overview", None, None, None, fn, platform=platform)

    @mcp.tool(
        name="get_performance_summary",
        description=(
            "Totals for a period (spend, clicks, impressions, conversions, conversion value, "
            "CTR, CPC, cost per conversion, ROAS) per account and overall, each compared "
            "with the previous period of the same length. To compare Google Ads with Meta "
            "Ads, call once per platform: never add their conversions together."
        ),
        title="Get performance summary",
        annotations=_read_only("Get performance summary"),
        meta=SECURITY,
    )
    async def get_performance_summary(
        start_date: StartDate = None,
        end_date: EndDate = None,
        accounts: Accounts = None,
        platform: AdPlatform = "all",
    ) -> dict[str, Any]:
        s0, e0 = _period(start_date, end_date)
        days = (e0 - s0).days + 1
        prev_end = s0 - timedelta(days=1)
        prev_start = prev_end - timedelta(days=days - 1)
        return await _run(
            "get_performance_summary",
            s0,
            e0,
            accounts,
            lambda s, scope: service.compare(s, scope, prev_start, prev_end),
            platform=platform,
        )

    @mcp.tool(
        name="get_performance_trend",
        description=(
            "Spend, clicks, conversions, value and ratios per day, week or month for a "
            "period, per account. Use for questions about change over time."
        ),
        title="Get performance trend",
        annotations=_read_only("Get performance trend"),
        meta=SECURITY,
    )
    async def get_performance_trend(
        start_date: StartDate = None,
        end_date: EndDate = None,
        granularity: Annotated[
            Literal["day", "week", "month"], Field(description="Size of each period.")
        ] = "day",
        accounts: Accounts = None,
        platform: AdPlatform = "all",
        campaign_ids: CampaignIds = None,
    ) -> dict[str, Any]:
        return await _run(
            "get_performance_trend",
            start_date,
            end_date,
            accounts,
            lambda s, scope: service.trend(s, scope, granularity, campaign_ids),
            platform=platform,
        )

    @mcp.tool(
        name="get_performance_report",
        description=(
            "Rank campaigns, ad groups (Meta: ad sets), ads, keywords, search terms, "
            "Performance Max asset groups or Shopping products by a metric for a period, "
            "with filters. Keywords, search terms, asset groups and products are Google Ads "
            "only. Use for 'top', 'worst', 'which ... spent without converting' questions."
        ),
        title="Get performance report",
        annotations=_read_only("Get performance report"),
        meta=SECURITY,
    )
    async def get_performance_report(
        level: Annotated[
            Literal[
                "campaign", "ad_group", "ad", "keyword", "search_term", "asset_group", "product"
            ],
            Field(description="What to list."),
        ],
        start_date: StartDate = None,
        end_date: EndDate = None,
        sort_by: SortBy = "cost",
        order: Annotated[Literal["desc", "asc"], Field(description="desc = highest first.")] = (
            "desc"
        ),
        limit: Annotated[int, Field(ge=1, le=MAX_ROWS, description="Rows to return.")] = 20,
        accounts: Accounts = None,
        platform: AdPlatform = "all",
        campaign_ids: CampaignIds = None,
        channel: Annotated[
            str | None,
            Field(
                description="Campaign type, e.g. SEARCH, PERFORMANCE_MAX, SHOPPING (Google "
                "Ads) or META (every Meta Ads campaign)."
            ),
        ] = None,
        status: Annotated[
            Literal["ENABLED", "PAUSED", "REMOVED"] | None,
            Field(description="Only rows with this status."),
        ] = None,
        name_contains: Annotated[
            str | None, Field(description="Only rows whose name contains this text.")
        ] = None,
        min_cost: Annotated[
            Decimal | None, Field(ge=0, description="Only rows that spent at least this much.")
        ] = None,
        zero_conversions: Annotated[
            bool, Field(description="Only rows with no conversions in the period.")
        ] = False,
    ) -> dict[str, Any]:
        filters = service.Filters(
            campaign_ids=campaign_ids or [],
            channel=channel,
            status=status,
            name_contains=name_contains,
            min_cost=min_cost,
            zero_conversions=zero_conversions,
        )
        return await _run(
            "get_performance_report",
            start_date,
            end_date,
            accounts,
            lambda s, scope: service.ranked(
                s, scope, level, filters, sort_by, order == "desc", limit
            ),
            platform=platform,
        )

    @mcp.tool(
        name="get_insights",
        description=(
            "Rule-based diagnosis of a period: best performers (against the workspace's "
            "targets when set, otherwise relative to the account average), spend without "
            "conversions, alerts, prioritised recommendations for enabled campaigns, and "
            "answers to common business questions with which data sources each needs. Every "
            "insight has evidence, confidence, basis (target or account average), "
            "limitations and the target used. When 'sample.enough' is false, say there is "
            "too little data for firm conclusions. Spend without conversions is past spend, "
            "not a guaranteed saving. Use for 'how am I doing', 'what should I fix', weekly "
            "reports and what-changed questions. Thresholds are in 'rules'."
        ),
        title="Get insights and recommendations",
        annotations=_read_only("Get insights and recommendations"),
        meta=SECURITY,
    )
    async def get_insights(
        start_date: StartDate = None,
        end_date: EndDate = None,
        accounts: Accounts = None,
        platform: AdPlatform = "all",
    ) -> dict[str, Any]:
        return await _run(
            "get_insights",
            start_date,
            end_date,
            accounts,
            lambda s, scope: insights_service.insights(s, scope),
            platform=platform,
        )

    @mcp.tool(
        name="get_goal_progress",
        description=(
            "The workspace's business goals (objective, primary outcome, targets) and the "
            "current month's progress against each: month-to-date figure, projection to "
            "month end, and state (on_track, at_risk, off_track, unavailable, no_data). "
            "'unavailable' lines carry the reason (for example, revenue needs a store "
            "connection; leads need conversion actions mapped to lead outcomes): say so, "
            "never treat them as zero. Conversion value is platform-reported (Google or "
            "Meta), not revenue. "
            "Use for 'am I on track', 'how many leads this month' and goal questions."
        ),
        title="Get goal progress",
        annotations=_read_only("Get goal progress"),
        meta=SECURITY,
    )
    async def get_goal_progress(
        accounts: Accounts = None, platform: AdPlatform = "all"
    ) -> dict[str, Any]:
        return await _run(
            "get_goal_progress",
            None,
            None,
            accounts,
            lambda s, scope: goals.progress(s, scope),
            platform=platform,
        )

    @mcp.tool(
        name="get_performance_breakdown",
        description=(
            "Split a period's performance by device, country, hour of day (Google Ads only), "
            "day of week, or platform: Meta placements Facebook, Instagram, Audience "
            "Network, Messenger and Threads (Meta Ads only)."
        ),
        title="Get performance breakdown",
        annotations=_read_only("Get performance breakdown"),
        meta=SECURITY,
    )
    async def get_performance_breakdown(
        dimension: Annotated[
            Literal["device", "country", "hour", "day_of_week", "platform"],
            Field(description="How to split the figures."),
        ],
        start_date: StartDate = None,
        end_date: EndDate = None,
        accounts: Accounts = None,
        platform: AdPlatform = "all",
        campaign_ids: CampaignIds = None,
    ) -> dict[str, Any]:
        return await _run(
            "get_performance_breakdown",
            start_date,
            end_date,
            accounts,
            lambda s, scope: service.breakdown(s, scope, dimension, campaign_ids),
            platform=platform,
        )

    @mcp.tool(
        name="find_campaigns_and_ads",
        description=(
            "Find campaigns, ad groups or ad sets, asset groups, keywords and ads whose name "
            "or text "
            "contains some words, to get their ids for other questions."
        ),
        title="Find campaigns and ads",
        annotations=_read_only("Find campaigns and ads"),
        meta=SECURITY,
    )
    async def find_campaigns_and_ads(
        query: Annotated[str, Field(min_length=2, max_length=100, description="Words to find.")],
        accounts: Accounts = None,
        platform: AdPlatform = "all",
    ) -> dict[str, Any]:
        return await _run(
            "find_campaigns_and_ads",
            None,
            None,
            accounts,
            lambda s, scope: service.find_entities(s, scope, query),
            platform=platform,
        )

    @mcp.tool(
        name="get_store_sales",
        description=(
            "Shopify store sales for a period, compared with the previous period of the "
            "same length: orders, gross sales, discounts, refunds, net sales, average order "
            "value, units, new and returning customers, product cost, and with Google Ads "
            "spend: total ROAS (net sales / ad spend), ad spend per new customer and "
            "estimated profit. Also where orders came from (UTM source / referrer) and, "
            "optionally, sales per day. Use for sales, revenue, orders, AOV, customers, CAC "
            "and profit questions."
        ),
        title="Get store sales",
        annotations=_read_only("Get store sales"),
        meta=SECURITY,
    )
    async def get_store_sales(
        start_date: Annotated[
            date | None,
            Field(
                description="First day (YYYY-MM-DD), in the store's time zone. "
                "Default: 30 days before end_date."
            ),
        ] = None,
        end_date: EndDate = None,
        include_daily: Annotated[
            bool, Field(description="Add net sales, orders and ad spend per day.")
        ] = False,
    ) -> dict[str, Any]:
        async def fn(s, ws, s0, e0):
            out = await sales.summary(s, ws, s0, e0, include_daily=include_daily, products_limit=5)
            out["definitions"] = sales.__doc__
            return out

        return await _run_store("get_store_sales", start_date, end_date, fn)

    @mcp.tool(
        name="get_top_products",
        description=(
            "Best products in the Shopify store for a period: units, orders, net sales, "
            "product cost, gross profit and margin (profit only where Shopify has a cost "
            "per item). Sort by net sales, units or gross profit."
        ),
        title="Get top products",
        annotations=_read_only("Get top products"),
        meta=SECURITY,
    )
    async def get_top_products(
        start_date: StartDate = None,
        end_date: EndDate = None,
        sort_by: Annotated[
            Literal["net_sales", "units", "profit"], Field(description="What to rank by.")
        ] = "net_sales",
        limit: Annotated[int, Field(ge=1, le=50, description="How many products.")] = 10,
    ) -> dict[str, Any]:
        async def fn(s, ws, s0, e0):
            stores = await sales.stores(s, ws)
            out: dict[str, Any] = {
                "period": {"start": s0, "end": e0},
                "source": sales.SOURCE,
                "currencies": [],
            }
            by_currency: dict[str, list] = {}
            for st in stores:
                by_currency.setdefault(st["currency_code"] or "?", []).append(st["id"])
            for currency, ids in by_currency.items():
                out["currencies"].append(
                    {
                        "currency": currency,
                        "products": await sales.top_products(
                            s, ws, ids, s0, e0, limit, sort=sort_by
                        ),
                    }
                )
            return out

        return await _run_store("get_top_products", start_date, end_date, fn)

    @mcp.tool(
        name="get_website_traffic",
        description=(
            "Website traffic from Google Analytics 4 for a period, compared with the "
            "previous period of the same length, per GA4 property: sessions, engaged "
            "sessions and engagement rate, new users, page views, key events (GA4's "
            "'conversions'), ecommerce transactions and revenue as GA4 records them. Also "
            "sessions by channel (Organic Search, Paid Search, Direct, ...), top source / "
            "medium, top landing pages and, optionally, figures per day. Use for traffic, "
            "visitors, channel mix, landing page and on-site engagement questions."
        ),
        title="Get website traffic",
        annotations=_read_only("Get website traffic"),
        meta=SECURITY,
    )
    async def get_website_traffic(
        start_date: Annotated[
            date | None,
            Field(
                description="First day (YYYY-MM-DD), in the property's time zone. "
                "Default: 30 days before end_date."
            ),
        ] = None,
        end_date: EndDate = None,
        limit: Annotated[
            int, Field(ge=1, le=50, description="How many sources and landing pages.")
        ] = 10,
        include_daily: Annotated[bool, Field(description="Add figures per day.")] = False,
    ) -> dict[str, Any]:
        async def fn(s, ws, s0, e0):
            ga = await web.analytics(s, ws, s0, e0, include_daily=include_daily, limit=limit)
            return web.envelope(s0, e0) | {
                "analytics": ga,
                "warnings": web.warnings(ga, {"sites": []}, e0),
                "definitions": web.__doc__,
            }

        return await _run_web("get_website_traffic", "ga4", start_date, end_date, fn)

    @mcp.tool(
        name="get_search_performance",
        description=(
            "Organic Google Search performance from Google Search Console for a period, "
            "compared with the previous period, per site: clicks, impressions, CTR and "
            "average position, the top search queries and the top pages (ranked by clicks "
            "or impressions) and, optionally, figures per day. Use for SEO, organic "
            "search, keyword ranking and 'what do people search to find us' questions "
            "(for paid search terms use get_performance_report with search terms)."
        ),
        title="Get search performance",
        annotations=_read_only("Get search performance"),
        meta=SECURITY,
    )
    async def get_search_performance(
        start_date: Annotated[
            date | None,
            Field(
                description="First day (YYYY-MM-DD), Pacific Time as Search Console uses. "
                "Default: 30 days before end_date."
            ),
        ] = None,
        end_date: EndDate = None,
        sort_by: Annotated[
            Literal["clicks", "impressions"], Field(description="How to rank queries and pages.")
        ] = "clicks",
        limit: Annotated[int, Field(ge=1, le=50, description="How many queries and pages.")] = 10,
        include_daily: Annotated[bool, Field(description="Add figures per day.")] = False,
    ) -> dict[str, Any]:
        async def fn(s, ws, s0, e0):
            gsc = await web.search(
                s, ws, s0, e0, include_daily=include_daily, limit=limit, sort=sort_by
            )
            return web.envelope(s0, e0) | {
                "search": gsc,
                "warnings": web.warnings({"properties": []}, gsc, e0),
                "definitions": web.__doc__,
            }

        return await _run_web("get_search_performance", "gsc", start_date, end_date, fn)

    @mcp.tool(
        name="get_metric_definitions",
        description="How each metric is defined and calculated (for example ROAS or CTR).",
        title="Get metric definitions",
        annotations=_read_only("Get metric definitions"),
        meta=SECURITY,
    )
    async def get_metric_definitions() -> dict[str, Any]:
        _grant()
        return {
            "metrics": [
                {"name": m.name, "label": m.label, "unit": m.unit, "definition": m.definition}
                for m in METRICS.values()
            ],
            "source": service.SOURCE,
            "store_definitions": sales.__doc__,
            "website_definitions": web.__doc__,
        }
