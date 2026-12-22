"""Query services: one per kind of question. Each returns a standard envelope
(spec section 46): workspace, period, accounts, currency, results, totals, source,
data quality and warnings. Callers pass a tenant session, so Row Level Security
applies on top of the explicit workspace checks here.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import String, and_, case, cast, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.integrations.models import (
    AD_PLATFORMS,
    GOOGLE_ADS_PROVIDER,
    META_ADS_PROVIDER,
    AdAccount,
)
from getmatics.metrics import geo, quality
from getmatics.metrics.dictionary import BASE, SORTABLE, derive
from getmatics.sync import tables as t
from getmatics.tenancy.models import Workspace

SOURCE = "Google Ads (platform-reported; conversions are Google's, not verified sales)"
MAX_LIMIT = 200


class NotFound(Exception):
    pass


class BadRequest(ValueError):
    pass


def format_customer_id(value: int, platform: str = GOOGLE_ADS_PROVIDER) -> str:
    """As the platform shows it: Google 123-456-7890, Meta the digits after "act_"."""
    if platform == META_ADS_PROVIDER:
        return str(value)
    d = f"{value:010d}"
    return f"{d[:3]}-{d[3:6]}-{d[6:]}"


def parse_customer_id(value: str) -> int:
    """A Google customer id (with or without dashes) or a Meta ad account id."""
    digits = str(value).replace("-", "").strip().removeprefix("act_")
    if not digits.isdigit() or len(digits) > 20:
        raise BadRequest(f"Invalid account id: {value}")
    return int(digits)


Platform = Literal["google_ads", "meta_ads"]
PLATFORMS: tuple[str, ...] = AD_PLATFORMS


def parse_platform(value: str | None) -> str | None:
    """'google_ads', 'meta_ads' (also 'google', 'meta', 'facebook'), or None for all."""
    v = (value or "").strip().lower().replace(" ", "_").replace("-", "_")
    if v in ("", "all", "both", "any"):
        return None
    aliases = {"google": "google_ads", "meta": "meta_ads", "facebook": "meta_ads"}
    v = aliases.get(v, v)
    if v not in PLATFORMS:
        raise BadRequest("platform must be google_ads, meta_ads or all")
    return v


@dataclass
class Scope:
    workspace_id: uuid.UUID
    workspace_name: str
    accounts: list[quality.AccountRef]
    start: date
    end: date

    @property
    def platforms(self) -> set[str]:
        return {a.platform for a in self.accounts}

    @property
    def ids(self) -> list[uuid.UUID]:
        return [a.id for a in self.accounts]

    def by_id(self, account_id: uuid.UUID) -> quality.AccountRef:
        return next(a for a in self.accounts if a.id == account_id)


@dataclass
class Filters:
    campaign_ids: list[int] = field(default_factory=list)
    ad_group_ids: list[int] = field(default_factory=list)
    name_contains: str | None = None
    status: str | None = None  # ENABLED, PAUSED, REMOVED
    channel: str | None = None  # SEARCH, PERFORMANCE_MAX, SHOPPING, ...
    min_cost: Decimal | None = None
    min_clicks: int | None = None
    zero_conversions: bool = False


async def resolve(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    start: date,
    end: date,
    account_ids: list[str] | None = None,
    platform: str | None = None,
) -> Scope:
    """The workspace's selected ad accounts (Google Ads and Meta Ads), optionally only
    some of them or one platform's."""
    if start > end:
        raise BadRequest("start_date is after end_date")
    ws = await session.get(Workspace, workspace_id)
    if ws is None:
        raise NotFound("workspace")
    stmt = select(AdAccount).where(
        AdAccount.workspace_id == workspace_id, AdAccount.selected.is_(True)
    )
    if platform:
        stmt = stmt.where(AdAccount.platform == platform)
    if account_ids:
        stmt = stmt.where(AdAccount.customer_id.in_([parse_customer_id(a) for a in account_ids]))
    accounts = (await session.scalars(stmt.order_by(AdAccount.name))).all()
    if account_ids and len(accounts) != len(set(account_ids)):
        raise NotFound("ad account")
    return Scope(
        workspace_id=ws.id,
        workspace_name=ws.name,
        accounts=[
            quality.AccountRef(
                id=a.id,
                customer_id=format_customer_id(a.customer_id, a.platform),
                name=a.name,
                currency=a.currency_code,
                time_zone=a.time_zone,
                platform=a.platform,
            )
            for a in accounts
        ],
        start=start,
        end=end,
    )


def _sums(table) -> list[Any]:
    return [func.coalesce(func.sum(table.c[m]), 0).label(m) for m in BASE]


def _impression_share(table) -> list[Any]:
    sis = table.c.search_impression_share
    eligible = case((sis > 0, table.c.impressions / sis), else_=None)
    return [
        func.sum(eligible).label("eligible_impressions"),
        func.sum(case((sis > 0, table.c.impressions), else_=None)).label("is_impressions"),
        func.sum(eligible * table.c.search_budget_lost_impression_share).label("budget_lost"),
        func.sum(eligible * table.c.search_rank_lost_impression_share).label("rank_lost"),
    ]


def _with_metrics(row: dict[str, Any]) -> dict[str, Any]:
    raw_keys = set(BASE) | {"eligible_impressions", "is_impressions", "budget_lost", "rank_lost"}
    out = {k: v for k, v in row.items() if k not in raw_keys}
    out.update(derive(row))
    return out


def _totals(rows: list[dict[str, Any]], scope: Scope) -> tuple[dict | None, list[dict], list[str]]:
    """Totals per currency; a single total only when every row shares one currency."""
    by_currency: dict[str | None, dict[str, Any]] = {}
    for r in rows:
        acc = by_currency.setdefault(r.get("currency"), dict.fromkeys(BASE, 0))
        for m in BASE:
            acc[m] += r["_raw"][m] or 0
    per_currency = [{"currency": c, **derive(v)} for c, v in by_currency.items()]
    warnings = []
    if len(per_currency) > 1:
        warnings.append(
            "Accounts use different currencies, so amounts are not added together; "
            "totals are given per currency."
        )
        return None, per_currency, warnings
    return (per_currency[0] if per_currency else None), per_currency, warnings


def _sort_limit(rows, sort_by: str, descending: bool, limit: int) -> list[dict]:
    if sort_by not in SORTABLE:
        raise BadRequest(f"sort_by must be one of: {', '.join(SORTABLE)}")
    present = [r for r in rows if r.get(sort_by) is not None]
    missing = [r for r in rows if r.get(sort_by) is None]
    present.sort(key=lambda r: r[sort_by], reverse=descending)
    return (present + missing)[: max(1, min(limit, MAX_LIMIT))]


def _apply_filters(rows: list[dict], f: Filters) -> list[dict]:
    out = []
    for r in rows:
        if f.min_cost is not None and (r["cost"] or 0) < f.min_cost:
            continue
        if f.min_clicks is not None and (r["clicks"] or 0) < f.min_clicks:
            continue
        if f.zero_conversions and (r["conversions"] or 0) > 0:
            continue
        out.append(r)
    return out


def envelope(
    scope: Scope,
    q: quality.Quality,
    results: Any,
    totals: Any = None,
    totals_by_currency: list | None = None,
    warnings: list[str] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    currencies = {a.currency for a in scope.accounts}
    notes = list(warnings or [])
    if len(scope.platforms) > 1 and results:
        notes.append(CROSS_PLATFORM_NOTE)
    return {
        "workspace": {"id": scope.workspace_id, "name": scope.workspace_name},
        "period": {"start": scope.start, "end": scope.end},
        "accounts": [
            {
                "id": a.customer_id,
                "name": a.name,
                "platform": a.platform,
                "currency": a.currency,
                "time_zone": a.time_zone,
            }
            for a in scope.accounts
        ],
        "currency": currencies.pop() if len(currencies) == 1 else None,
        "results": results,
        "totals": totals,
        "totals_by_currency": totals_by_currency,
        "source": SOURCE,
        "data_quality": q.as_dict(),
        "warnings": [*notes, *q.warnings],
        **extra,
    }


CROSS_PLATFORM_NOTE = (
    "Google Ads and Meta Ads each count conversions with their own attribution, so one "
    "sale can be counted by both; compare conversions per platform rather than adding "
    "them up. Spend, clicks and impressions add up normally."
)

# --- ranked entity reports ------------------------------------------------------

Level = Literal[
    "account", "campaign", "ad_group", "ad", "keyword", "search_term", "asset_group", "product"
]

_LEVEL_TABLE = {
    "account": t.campaign_daily,
    "campaign": t.campaign_daily,
    "ad_group": t.ad_group_daily,
    "ad": t.ad_daily,
    "keyword": t.keyword_daily,
    "search_term": t.search_term_daily,
    "asset_group": t.asset_group_daily,
    "product": t.product_daily,
}
_LEVEL_REPORT = {
    "account": "campaign_daily",
    "campaign": "campaign_daily",
    "ad_group": "ad_group_daily",
    "ad": "ad_daily",
    "keyword": "keyword_daily",
    "search_term": "search_term_daily",
    "asset_group": "asset_group_daily",
    "product": "product_daily",
}


async def ranked(
    session: AsyncSession,
    scope: Scope,
    level: Level,
    filters: Filters | None = None,
    sort_by: str = "cost",
    descending: bool = True,
    limit: int = 25,
) -> dict[str, Any]:
    f = filters or Filters()
    fact = _LEVEL_TABLE[level]
    acc = AdAccount.__table__
    camp = t.campaigns.alias("c")
    group: list[Any] = [fact.c.ad_account_id]
    labels: list[Any] = []
    joins = fact.join(acc, acc.c.id == fact.c.ad_account_id)
    has_campaign = "campaign_id" in fact.c and level != "account"
    if has_campaign:
        joins = joins.outerjoin(
            camp,
            and_(
                camp.c.ad_account_id == fact.c.ad_account_id,
                camp.c.campaign_id == fact.c.campaign_id,
            ),
        )
        group.append(fact.c.campaign_id)
        labels += [
            func.max(camp.c.name).label("campaign"),
            func.max(camp.c.channel_type).label("channel"),
        ]
    if level == "campaign":
        labels += [
            func.max(camp.c.status).label("status"),
            func.max(camp.c.bidding_strategy_type).label("bidding_strategy"),
            (func.max(camp.c.budget_amount_micros) / 1_000_000.0).label("daily_budget"),
        ]
    if "ad_group_id" in fact.c:
        ag = t.ad_groups.alias("ag")
        joins = joins.outerjoin(
            ag,
            and_(
                ag.c.ad_account_id == fact.c.ad_account_id, ag.c.ad_group_id == fact.c.ad_group_id
            ),
        )
        group.append(fact.c.ad_group_id)
        labels.append(func.max(ag.c.name).label("ad_group"))
    if level == "ad":
        ad = t.ads.alias("ad")
        joins = joins.outerjoin(
            ad,
            and_(
                ad.c.ad_account_id == fact.c.ad_account_id,
                ad.c.ad_group_id == fact.c.ad_group_id,
                ad.c.ad_id == fact.c.ad_id,
            ),
        )
        group.append(fact.c.ad_id)
        labels += [
            func.max(ad.c.type).label("ad_type"),
            func.max(ad.c.status).label("status"),
            func.max(cast(ad.c.headlines, String)).label("headlines"),
            func.max(cast(ad.c.final_urls, String)).label("final_urls"),
        ]
    if level == "keyword":
        kw = t.keywords.alias("kw")
        joins = joins.outerjoin(
            kw,
            and_(
                kw.c.ad_account_id == fact.c.ad_account_id,
                kw.c.ad_group_id == fact.c.ad_group_id,
                kw.c.criterion_id == fact.c.criterion_id,
            ),
        )
        group.append(fact.c.criterion_id)
        labels += [
            func.max(kw.c.text).label("keyword"),
            func.max(kw.c.match_type).label("match_type"),
            func.max(kw.c.status).label("status"),
            func.max(kw.c.quality_score).label("quality_score"),
        ]
    if level == "search_term":
        group += [fact.c.search_term, fact.c.match_type]
    if level == "asset_group":
        agp = t.asset_groups.alias("agp")
        joins = joins.outerjoin(
            agp,
            and_(
                agp.c.ad_account_id == fact.c.ad_account_id,
                agp.c.asset_group_id == fact.c.asset_group_id,
            ),
        )
        group.append(fact.c.asset_group_id)
        labels += [
            func.max(agp.c.name).label("asset_group"),
            func.max(agp.c.status).label("status"),
        ]
    if level == "product":
        group.append(fact.c.product_item_id)
        labels += [
            func.max(fact.c.product_title).label("product_title"),
            func.max(fact.c.product_brand).label("product_brand"),
        ]

    aggs = _sums(fact)
    if level in ("account", "campaign"):
        aggs += _impression_share(fact)
    stmt = (
        select(*group, *labels, *aggs)
        .select_from(joins)
        .where(
            fact.c.workspace_id == scope.workspace_id,
            fact.c.ad_account_id.in_(scope.ids),
            fact.c.date.between(scope.start, scope.end),
        )
        .group_by(*group)
    )
    if f.campaign_ids and "campaign_id" in fact.c:
        stmt = stmt.where(fact.c.campaign_id.in_(f.campaign_ids))
    if f.ad_group_ids and "ad_group_id" in fact.c:
        stmt = stmt.where(fact.c.ad_group_id.in_(f.ad_group_ids))
    if f.channel and has_campaign:
        stmt = stmt.where(camp.c.channel_type == f.channel.upper())
    if f.status and level == "campaign":
        stmt = stmt.where(camp.c.status == f.status.upper())
    if f.name_contains:
        needle = f"%{f.name_contains}%"
        target = {
            "campaign": camp.c.name,
            "search_term": fact.c.search_term,
            "product": fact.c.product_title,
        }.get(level)
        if target is not None:
            stmt = stmt.where(target.ilike(needle))
    rows = []
    for r in (await session.execute(stmt)).mappings():
        d = dict(r)
        a = scope.by_id(d.pop("ad_account_id"))
        raw = {m: d.get(m) for m in BASE}
        item = {
            "account": a.customer_id,
            "account_name": a.name,
            "platform": a.platform,
            "currency": a.currency,
            **_with_metrics(d),
        }
        if level == "account":
            item = {
                "account": a.customer_id,
                "account_name": a.name,
                "platform": a.platform,
                "currency": a.currency,
                **{k: v for k, v in item.items() if k not in ("campaign_id",)},
            }
        item["_raw"] = raw
        rows.append(item)
    rows = _apply_filters(rows, f)
    totals, per_currency, warnings = _totals(rows, scope)
    count = len(rows)
    facets = _facets(rows, level)
    top = _sort_limit(rows, sort_by, descending, limit)
    for r in top:
        r.pop("_raw", None)
    q = await quality.assess(session, scope.accounts, _LEVEL_REPORT[level], scope.start, scope.end)
    if level == "search_term":
        warnings.append(
            "Google hides low-volume search terms for privacy, so search-term totals are "
            "lower than campaign totals. Performance Max search terms are not included."
        )
    return envelope(
        scope,
        q,
        top,
        totals,
        per_currency,
        warnings,
        level=level,
        total_rows=count,
        sort_by=sort_by,
        facets=facets,
    )


def _facets(rows: list[dict], level: str) -> dict[str, Any]:
    """Counts over every matching row (not only the returned page): how many converted,
    spend on rows without conversions, and per match type / status where they exist.
    Money is only added up when all rows share one currency."""
    one_currency = len({r.get("currency") for r in rows}) <= 1

    def bucket() -> dict[str, Any]:
        return {"count": 0, "cost": 0 if one_currency else None, "conversions": 0}

    out: dict[str, Any] = {
        "converting": 0,
        "non_converting": 0,
        "non_converting_cost": 0 if one_currency else None,
    }
    by_match: dict[str, dict[str, Any]] = {}
    by_status: dict[str, int] = {}
    for r in rows:
        conv = r.get("conversions") or 0
        cost = r.get("cost") or 0
        if conv > 0:
            out["converting"] += 1
        else:
            out["non_converting"] += 1
            if one_currency:
                out["non_converting_cost"] += cost
        if level in ("keyword", "search_term"):
            b = by_match.setdefault(str(r.get("match_type") or "UNKNOWN"), bucket())
            b["count"] += 1
            b["conversions"] += conv
            if one_currency:
                b["cost"] += cost
        if r.get("status"):
            by_status[str(r["status"])] = by_status.get(str(r["status"]), 0) + 1
    if by_match:
        out["by_match_type"] = by_match
    if by_status:
        out["by_status"] = by_status
    return out


async def account_summary(
    session: AsyncSession, scope: Scope, campaign_ids: list[int] | None = None
) -> dict[str, Any]:
    f = Filters(campaign_ids=campaign_ids or [])
    return await ranked(session, scope, "account", f, sort_by="cost", limit=MAX_LIMIT)


# --- trend, comparison, breakdowns ----------------------------------------------


TREND_LEVELS = ("campaign", "ad_group", "keyword", "search_term", "product")


async def trend(
    session: AsyncSession,
    scope: Scope,
    granularity: Literal["day", "week", "month"] = "day",
    campaign_ids: list[int] | None = None,
    level: str = "campaign",
    split_by_campaign: bool = False,
) -> dict[str, Any]:
    """Series over time. `level` picks the fact table (search terms differ from campaign
    totals because Google hides rare terms); `split_by_campaign` adds campaign_id to each
    row, for per-campaign sparklines."""
    if level not in TREND_LEVELS:
        raise BadRequest(f"level must be one of: {', '.join(TREND_LEVELS)}")
    f = _LEVEL_TABLE[level]
    bucket = func.date_trunc(granularity, f.c.date).cast(t.campaign_daily.c.date.type)
    group: list[Any] = [bucket, f.c.ad_account_id]
    if split_by_campaign:
        group.append(f.c.campaign_id)
    stmt = (
        select(bucket.label("period"), *group[1:], *_sums(f))
        .where(
            f.c.workspace_id == scope.workspace_id,
            f.c.ad_account_id.in_(scope.ids),
            f.c.date.between(scope.start, scope.end),
        )
        .group_by(*group)
    )
    if campaign_ids:
        stmt = stmt.where(f.c.campaign_id.in_(campaign_ids))
    rows = [dict(r) for r in (await session.execute(stmt)).mappings()]
    warnings: list[str] = []
    if granularity == "month" and level == "campaign" and not split_by_campaign:
        # Months before the daily window come from monthly totals.
        m = t.campaign_monthly
        daily_months = {(r["ad_account_id"], r["period"]) for r in rows}
        mstmt = (
            select(m.c.month.label("period"), m.c.ad_account_id, *_sums(m))
            .where(
                m.c.workspace_id == scope.workspace_id,
                m.c.ad_account_id.in_(scope.ids),
                m.c.month.between(scope.start.replace(day=1), scope.end),
            )
            .group_by(m.c.month, m.c.ad_account_id)
        )
        if campaign_ids:
            mstmt = mstmt.where(m.c.campaign_id.in_(campaign_ids))
        older = [
            dict(r)
            for r in (await session.execute(mstmt)).mappings()
            if (r["ad_account_id"], r["period"]) not in daily_months
        ]
        if older:
            warnings.append("Months older than 37 months come from Google's monthly totals.")
        rows += older
    results = []
    for r in rows:
        a = scope.by_id(r.pop("ad_account_id"))
        results.append({"account": a.customer_id, "currency": a.currency, **_with_metrics(r)})
    results.sort(key=lambda r: (r["period"], r["account"], r.get("campaign_id") or 0))
    q = await quality.assess(session, scope.accounts, _LEVEL_REPORT[level], scope.start, scope.end)
    return envelope(scope, q, results, warnings=warnings, granularity=granularity, level=level)


def _change(a: Any, b: Any) -> dict[str, Any]:
    if a is None or b is None:
        return {"current": a, "previous": b, "change": None, "change_pct": None}
    diff = a - b
    pct = (Decimal(diff) / Decimal(b) * 100).quantize(Decimal("0.1")) if b else None
    return {"current": a, "previous": b, "change": diff, "change_pct": pct}


async def compare(
    session: AsyncSession,
    current: Scope,
    previous_start: date,
    previous_end: date,
    campaign_ids: list[int] | None = None,
) -> dict[str, Any]:
    previous = Scope(
        current.workspace_id, current.workspace_name, current.accounts, previous_start, previous_end
    )
    a = await account_summary(session, current, campaign_ids)
    b = await account_summary(session, previous, campaign_ids)
    keys = [
        "impressions",
        "clicks",
        "cost",
        "conversions",
        "conversions_value",
        "ctr",
        "avg_cpc",
        "conversion_rate",
        "cost_per_conversion",
        "roas",
    ]
    prev_by = {r["account"]: r for r in b["results"]}
    results = []
    for r in a["results"]:
        p = prev_by.get(r["account"], {})
        results.append(
            {
                "account": r["account"],
                "account_name": r["account_name"],
                "currency": r["currency"],
                **{k: _change(r.get(k), p.get(k)) for k in keys},
            }
        )
    totals = None
    if a["totals"]:
        # No earlier data (for example, history not imported yet) still shows this period.
        prev_totals = b["totals"] or {}
        totals = {k: _change(a["totals"].get(k), prev_totals.get(k)) for k in keys}
    q = await quality.assess(
        session,
        current.accounts,
        "campaign_daily",
        min(current.start, previous_start),
        max(current.end, previous_end),
    )
    out = envelope(
        current, q, results, totals, warnings=[w for w in a["warnings"] if "currencies" in w]
    )
    out["previous_period"] = {"start": previous_start, "end": previous_end}
    out["last_activity"] = None if results else await last_activity(session, current)
    return out


async def last_activity(session: AsyncSession, scope: Scope) -> date | None:
    """The latest day with any imported campaign activity, for an empty period."""
    f = t.campaign_daily
    return (
        await session.execute(
            select(func.max(f.c.date)).where(
                f.c.workspace_id == scope.workspace_id,
                f.c.ad_account_id.in_(scope.ids),
            )
        )
    ).scalar_one_or_none()


Dimension = Literal["device", "country", "hour", "day_of_week", "platform"]
# Meta placements ("platform" breakdown): Facebook, Instagram, ...
PLACEMENT_NAMES = {
    "facebook": "Facebook",
    "instagram": "Instagram",
    "audience_network": "Audience Network",
    "messenger": "Messenger",
    "threads": "Threads",
}
_DOW = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


async def breakdown(
    session: AsyncSession, scope: Scope, dimension: Dimension, campaign_ids: list[int] | None = None
) -> dict[str, Any]:
    note = None
    if dimension == "day_of_week":
        f = t.campaign_daily
        key = func.extract("isodow", f.c.date).label("segment")
        report = "campaign_daily"
        where = []
    else:
        f = t.campaign_segment_daily
        key = f.c.segment_value.label("segment")
        report = {
            "device": "device_daily",
            "country": "country_daily",
            "hour": "hour_daily",
            "platform": "platform_daily",
        }[dimension]
        where = [f.c.segment_type == dimension]
    if dimension == "platform":
        # Only Meta splits by placement; Google accounts have no such rows.
        scope = Scope(
            workspace_id=scope.workspace_id,
            workspace_name=scope.workspace_name,
            accounts=[a for a in scope.accounts if a.platform == META_ADS_PROVIDER],
            start=scope.start,
            end=scope.end,
        )
        note = "The Facebook / Instagram split needs a Meta Ads account in this workspace."
    elif dimension == "hour":
        # Meta's hourly figures are not imported (Meta keeps them 13 months only).
        scope = Scope(
            workspace_id=scope.workspace_id,
            workspace_name=scope.workspace_name,
            accounts=[a for a in scope.accounts if a.platform != META_ADS_PROVIDER],
            start=scope.start,
            end=scope.end,
        )
        note = "Hour of day is available for Google Ads accounts only."
    stmt = (
        select(key, f.c.ad_account_id, *_sums(f))
        .where(
            f.c.workspace_id == scope.workspace_id,
            f.c.ad_account_id.in_(scope.ids),
            f.c.date.between(scope.start, scope.end),
            *where,
        )
        .group_by(key, f.c.ad_account_id)
    )
    if campaign_ids:
        stmt = stmt.where(f.c.campaign_id.in_(campaign_ids))
    rows = []
    for r in (await session.execute(stmt)).mappings():
        d = dict(r)
        a = scope.by_id(d.pop("ad_account_id"))
        seg = d.pop("segment")
        if dimension == "day_of_week":
            seg = _DOW[int(seg) - 1]
        elif dimension == "hour":
            seg = int(seg)
        names: dict[str, Any] = {}
        if dimension == "platform":
            names = {"placement": PLACEMENT_NAMES.get(str(seg), str(seg).replace("_", " "))}
        if dimension == "country":
            code, name = geo.country(seg)
            names = {"country_code": code, "country_name": name}
        rows.append(
            {
                "segment": seg,
                **names,
                "account": a.customer_id,
                "platform": a.platform,
                "currency": a.currency,
                "_raw": {m: d.get(m) for m in BASE},
                **_with_metrics(d),
            }
        )
    totals, per_currency, warnings = _totals(rows, scope)
    for r in rows:
        r.pop("_raw")
    order = {d: i for i, d in enumerate(_DOW)}
    rows.sort(
        key=lambda r: (
            order.get(r["segment"], r["segment"])
            if dimension not in ("device", "platform")
            else -float(r["cost"] or 0),
            r["account"],
        )
    )
    if dimension == "country":
        warnings.append("Countries are where people were, not where they showed interest.")
    if note and not scope.accounts:
        warnings.append(note)
    q = await quality.assess(session, scope.accounts, report, scope.start, scope.end)
    return envelope(scope, q, rows, totals, per_currency, warnings, dimension=dimension)


# --- lookup and status ------------------------------------------------------------


async def find_entities(
    session: AsyncSession, scope: Scope, query: str, limit: int = 25
) -> dict[str, Any]:
    needle = f"%{query.strip()}%"
    if len(query.strip()) < 2:
        raise BadRequest("Search for at least 2 characters")
    parts = []
    for kind, table, id_col, name_col, extra in [
        ("campaign", t.campaigns, "campaign_id", "name", "channel_type"),
        ("ad_group", t.ad_groups, "ad_group_id", "name", "campaign_id"),
        ("asset_group", t.asset_groups, "asset_group_id", "name", "campaign_id"),
        ("keyword", t.keywords, "criterion_id", "text", "ad_group_id"),
        ("ad", t.ads, "ad_id", "name", "ad_group_id"),
    ]:
        name = table.c[name_col]
        match = name.ilike(needle)
        if kind == "ad":
            name = func.coalesce(table.c.name, cast(table.c.headlines, String))
            match = or_(table.c.name.ilike(needle), cast(table.c.headlines, String).ilike(needle))
        parts.append(
            select(
                literal(kind).label("type"),
                table.c.ad_account_id,
                table.c[id_col].label("id"),
                name.label("name"),
                cast(table.c[extra], String).label("context"),
                table.c.status,
            ).where(
                table.c.workspace_id == scope.workspace_id,
                table.c.ad_account_id.in_(scope.ids),
                match,
            )
        )
    rows = await session.execute(parts[0].union_all(*parts[1:]).limit(min(limit, MAX_LIMIT)))
    results = []
    for r in rows.mappings():
        a = scope.by_id(r["ad_account_id"])
        results.append(
            {
                "type": r["type"],
                "id": r["id"],
                "name": r["name"],
                "context": r["context"],
                "status": r["status"],
                "account": a.customer_id,
            }
        )
    q = quality.Quality()
    return envelope(scope, q, results, query=query)


async def data_status(session: AsyncSession, scope: Scope) -> dict[str, Any]:
    cov = (
        (
            await session.execute(
                select(t.data_coverage).where(t.data_coverage.c.ad_account_id.in_(scope.ids))
            )
        )
        .mappings()
        .all()
    )
    jobs = dict(
        (
            await session.execute(
                select(t.sync_jobs.c.ad_account_id, func.count())
                .where(
                    t.sync_jobs.c.ad_account_id.in_(scope.ids),
                    t.sync_jobs.c.status.in_(["queued", "running"]),
                )
                .group_by(t.sync_jobs.c.ad_account_id)
            )
        ).all()
    )
    results = []
    for a in scope.accounts:
        mine = {c["report"]: c for c in cov if c["ad_account_id"] == a.id}
        daily = mine.get("campaign_daily")
        monthly = mine.get("campaign_monthly")
        results.append(
            {
                "account": a.customer_id,
                "account_name": a.name,
                "platform": a.platform,
                "currency": a.currency,
                "time_zone": a.time_zone,
                "daily_data_from": daily["first_date"] if daily else None,
                "daily_data_to": daily["last_date"] if daily else None,
                "monthly_totals_from": monthly["first_date"] if monthly else None,
                "last_synced_at": max((c["last_synced_at"] for c in mine.values()), default=None),
                "import_running": jobs.get(a.id, 0) > 0,
                "reports": {
                    k: {"from": v["first_date"], "to": v["last_date"]} for k, v in mine.items()
                },
            }
        )
    q = await quality.assess(session, scope.accounts, "campaign_daily", scope.start, scope.end)
    return envelope(scope, q, results)


async def workspaces_and_accounts(session: AsyncSession) -> list[dict[str, Any]]:
    """Every workspace the signed-in user can read, with its selected accounts."""
    ws = (await session.scalars(select(Workspace).order_by(Workspace.name))).all()
    accounts = (
        await session.scalars(
            select(AdAccount).where(AdAccount.selected.is_(True)).order_by(AdAccount.name)
        )
    ).all()
    return [
        {
            "id": w.id,
            "name": w.name,
            "accounts": [
                {
                    "id": format_customer_id(a.customer_id, a.platform),
                    "name": a.name,
                    "platform": a.platform,
                    "currency": a.currency_code,
                    "time_zone": a.time_zone,
                }
                for a in accounts
                if a.workspace_id == w.id
            ],
        }
        for w in ws
    ]
