"""Sample data: a made-up Google Ads account for reviewers and demos.

The ChatGPT plugin directory review needs a test login that already has data,
without connecting a real Google account. This module gives a user an
organization "Northwind Outdoor (sample)" with one ad account full of
generated, realistic-looking numbers for the last 6 months: 5 campaigns
(Search, Performance Max, Shopping, a paused Display campaign), ad groups,
ads, keywords, search terms, products, device, hour and country breakdowns,
and two conversion actions.

The numbers are deterministic for a given day, so running ``refresh`` again only
adds the days that are missing (run it daily, or let the sync loop do it).
Nothing is ever fetched from Google: the integration's provider is "demo", which
the sync planner skips.

  python -m getmatics.demo_data create --email reviewer@example.com
      Give this user (who must have signed in once) a sample organization.
  python -m getmatics.demo_data refresh
      Add the missing days to every sample account, up to yesterday.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import math
import random
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.db import system_session
from getmatics.integrations.models import (
    DEMO_PROVIDER,
    AdAccount,
    Integration,
    IntegrationStatus,
)
from getmatics.metrics import targets
from getmatics.sync import dates
from getmatics.sync import tables as t
from getmatics.tenancy import service as tenancy
from getmatics.tenancy.models import User

ORG_NAME = "Northwind Outdoor (sample)"
CUSTOMER_ID = 1234567890  # shown as 123-456-7890; never a real account in our data
CURRENCY = "USD"
TIME_ZONE = "America/New_York"
HISTORY_MONTHS = 6
PAUSED_DAYS_AGO = 35  # the Display campaign stopped this many days ago

PURCHASE, ADD_TO_CART = 9001, 9002
CENT = Decimal("0.01")
COUNTRIES = {"2840": 0.86, "2124": 0.14}  # United States, Canada
DEVICES = {"MOBILE": 0.58, "DESKTOP": 0.36, "TABLET": 0.06}
# Share of a day's traffic per hour (evening peak), normalised below.
_HOUR_SHAPE = [0.4 + 0.6 * math.sin(math.pi * max(0, h - 6) / 17) ** 2 for h in range(24)]
HOURS = {str(h): w / sum(_HOUR_SHAPE) for h, w in enumerate(_HOUR_SHAPE)}


@dataclass(frozen=True)
class Child:
    id: int
    name: str
    weight: float  # share of the parent's traffic
    conv_rate: float  # relative to the parent's conversion rate (1 = same)
    extra: dict[str, Any] | None = None


@dataclass(frozen=True)
class Campaign:
    id: int
    name: str
    channel: str
    bidding: str
    budget: float  # daily, account currency
    clicks: float  # typical clicks a day
    cpc: float
    conv_rate: float
    order_value: float
    trend: float = 0.0  # change in clicks over the 6 months (0.2 = +20%)
    recent_roas_drop: float = 0.0  # conversion rate drop over the last 21 days
    paused: bool = False
    ad_groups: tuple[Child, ...] = ()
    keywords: tuple[Child, ...] = ()  # extra = {"ad_group": id, "match": ..., "qs": ...}
    search_terms: tuple[Child, ...] = ()  # extra = {"ad_group": id, "match": ...}
    products: tuple[Child, ...] = ()  # extra = {"brand": ...}
    asset_groups: tuple[Child, ...] = ()


C = Child


def kw(id: int, text: str, weight: float, cr: float, ag: int, match: str, qs: int) -> Child:
    return Child(id, text, weight, cr, {"ad_group": ag, "match": match, "qs": qs})


def term(text: str, weight: float, cr: float, ag: int, match: str) -> Child:
    return Child(0, text, weight, cr, {"ad_group": ag, "match": match})


BOOTS_AG, TENTS_AG, BRAND_AG, SHOP_AG, DISPLAY_AG = 501, 502, 503, 504, 505
PRODUCTS = (
    C(0, "Trailblazer Waterproof Hiking Boot", 0.22, 1.3, {"id": "NW-BOOT-01"}),
    C(0, "Summit Lightweight Trail Runner", 0.16, 1.1, {"id": "NW-SHOE-02"}),
    C(0, "Ridgeline 2-Person Backpacking Tent", 0.18, 0.9, {"id": "NW-TENT-03"}),
    C(0, "Basecamp 4-Person Family Tent", 0.12, 0.7, {"id": "NW-TENT-04"}),
    C(0, "Alpine 20°F Down Sleeping Bag", 0.14, 1.0, {"id": "NW-BAG-05"}),
    C(0, "Merino Wool Hiking Socks (3 pack)", 0.10, 1.6, {"id": "NW-SOCK-06"}),
    C(0, "Trekking Poles Carbon Pair", 0.08, 0.3, {"id": "NW-POLE-07"}),
)

CAMPAIGNS: tuple[Campaign, ...] = (
    Campaign(
        id=101,
        name="Search - Brand",
        channel="SEARCH",
        bidding="TARGET_IMPRESSION_SHARE",
        budget=60,
        clicks=70,
        cpc=0.45,
        conv_rate=0.11,
        order_value=118,
        ad_groups=(C(BRAND_AG, "Brand terms", 1.0, 1.0),),
        keywords=(
            kw(7001, "northwind outdoor", 0.7, 1.05, BRAND_AG, "EXACT", 10),
            kw(7002, "northwind boots", 0.3, 0.9, BRAND_AG, "PHRASE", 9),
        ),
        search_terms=(
            term("northwind outdoor", 0.55, 1.05, BRAND_AG, "EXACT"),
            term("northwind outdoor coupon", 0.15, 0.8, BRAND_AG, "NEAR_EXACT"),
            term("northwind boots review", 0.30, 0.95, BRAND_AG, "PHRASE"),
        ),
    ),
    Campaign(
        id=102,
        name="Search - Hiking Boots & Tents",
        channel="SEARCH",
        bidding="MAXIMIZE_CONVERSIONS",
        budget=140,
        clicks=150,
        cpc=0.92,
        conv_rate=0.032,
        order_value=126,
        trend=0.15,
        recent_roas_drop=0.35,
        ad_groups=(
            C(BOOTS_AG, "Hiking boots", 0.6, 1.15),
            C(TENTS_AG, "Tents", 0.4, 0.78),
        ),
        keywords=(
            kw(7101, "waterproof hiking boots", 0.30, 1.3, BOOTS_AG, "PHRASE", 8),
            kw(7102, "hiking boots", 0.22, 0.9, BOOTS_AG, "BROAD", 6),
            kw(7103, "best hiking shoes", 0.08, 0.0, BOOTS_AG, "BROAD", 4),
            kw(7104, "backpacking tent", 0.25, 1.0, TENTS_AG, "PHRASE", 7),
            kw(7105, "family camping tent", 0.15, 0.5, TENTS_AG, "BROAD", 5),
        ),
        search_terms=(
            term("waterproof hiking boots women", 0.20, 1.4, BOOTS_AG, "PHRASE"),
            term("hiking boots near me", 0.12, 0.5, BOOTS_AG, "BROAD"),
            term("how to clean hiking boots", 0.09, 0.0, BOOTS_AG, "BROAD"),
            term("best hiking shoes 2026", 0.07, 0.1, BOOTS_AG, "BROAD"),
            term("mens wide hiking boots", 0.12, 1.2, BOOTS_AG, "PHRASE"),
            term("2 person backpacking tent", 0.18, 1.2, TENTS_AG, "PHRASE"),
            term("tent rental", 0.06, 0.0, TENTS_AG, "BROAD"),
            term("large family tent 6 person", 0.16, 0.6, TENTS_AG, "BROAD"),
        ),
    ),
    Campaign(
        id=103,
        name="Performance Max - All Products",
        channel="PERFORMANCE_MAX",
        bidding="MAXIMIZE_CONVERSION_VALUE",
        budget=180,
        clicks=210,
        cpc=0.68,
        conv_rate=0.027,
        order_value=134,
        trend=0.35,
        products=PRODUCTS,
        asset_groups=(
            C(601, "Footwear", 0.55, 1.1),
            C(602, "Camping gear", 0.45, 0.88),
        ),
    ),
    Campaign(
        id=104,
        name="Shopping - Tents",
        channel="SHOPPING",
        bidding="MANUAL_CPC",
        budget=50,
        clicks=55,
        cpc=0.74,
        conv_rate=0.021,
        order_value=162,
        trend=-0.1,
        ad_groups=(C(SHOP_AG, "All tents", 1.0, 1.0),),
        products=tuple(p for p in PRODUCTS if "Tent" in p.name),
    ),
    Campaign(
        id=105,
        name="Display - Remarketing",
        channel="DISPLAY",
        bidding="TARGET_CPA",
        budget=25,
        clicks=40,
        cpc=0.38,
        conv_rate=0.006,
        order_value=110,
        paused=True,
        ad_groups=(C(DISPLAY_AG, "Site visitors 30 days", 1.0, 1.0),),
    ),
)

ADS = {
    BRAND_AG: (8001, ["Northwind Outdoor Official", "Free Shipping Over $75"]),
    BOOTS_AG: (8002, ["Waterproof Hiking Boots", "Built For The Trail"]),
    TENTS_AG: (8003, ["Backpacking Tents From $189", "Ultralight And Weatherproof"]),
    SHOP_AG: (8004, []),
    DISPLAY_AG: (8005, ["Still Thinking It Over?"]),
}

DAILY_REPORTS = (
    "campaign_daily",
    "conversion_action_daily",
    "ad_group_daily",
    "ad_daily",
    "keyword_daily",
    "search_term_daily",
    "device_daily",
    "hour_daily",
    "country_daily",
    "asset_group_daily",
    "product_daily",
)
ENTITY_REPORTS = (
    "campaigns",
    "ad_groups",
    "ads",
    "keywords",
    "conversion_actions",
    "asset_groups",
)


# --- number generation ------------------------------------------------------------


def _rng(*key: Any) -> random.Random:
    digest = hashlib.sha256(repr(key).encode()).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


@dataclass
class Day:
    impressions: int
    clicks: int
    cost_micros: int
    conversions: Decimal
    conversions_value: Decimal
    carts: Decimal  # "Add to cart": counted in all_conversions only

    def row(self) -> dict[str, Any]:
        return {
            "impressions": self.impressions,
            "clicks": self.clicks,
            "cost_micros": self.cost_micros,
            "conversions": self.conversions,
            "conversions_value": self.conversions_value,
            "all_conversions": self.conversions + self.carts,
            "all_conversions_value": self.conversions_value,
        }


def campaign_day(c: Campaign, d: date, today: date) -> Day | None:
    if c.paused and d > today - timedelta(days=PAUSED_DAYS_AGO):
        return None
    r = _rng("campaign", c.id, d)
    age = (today - d).days  # 0 = today
    progress = 1 - min(age, 183) / 183  # 0 six months ago, 1 today
    weekday = [1.05, 1.08, 1.04, 1.0, 0.94, 0.88, 0.96][d.weekday()]
    clicks = max(0, round(c.clicks * (1 + c.trend * progress) * weekday * r.uniform(0.85, 1.15)))
    if c.budget and clicks * c.cpc > c.budget:  # limited by budget
        clicks = int(c.budget / c.cpc)
    cpc = c.cpc * r.uniform(0.9, 1.1) * (1 + 0.08 * progress)
    impressions = round(clicks / (0.09 if c.channel == "SEARCH" else 0.012) * r.uniform(0.85, 1.15))
    rate = c.conv_rate * r.uniform(0.75, 1.25)
    if c.recent_roas_drop and age <= 21:
        rate *= 1 - c.recent_roas_drop
    conversions = clicks * rate
    if age <= 3:  # recent days: conversions still arriving
        conversions *= (0.55, 0.75, 0.88, 0.95)[age]
    conv = Decimal(str(round(conversions, 2)))
    value = Decimal(str(round(float(conv) * c.order_value * r.uniform(0.85, 1.15), 2)))
    carts = Decimal(str(round(clicks * rate * 3.2, 2)))
    return Day(impressions, clicks, round(clicks * cpc * 1_000_000), conv, value, carts)


def split(day: Day, parts: list[tuple[Any, float, float]], seed: Any) -> list[tuple[Any, Day]]:
    """Split a day's numbers between children (weight, relative conversion rate) so
    that the children add up exactly to the parent."""
    r = _rng("split", seed)
    weights = [w * r.uniform(0.85, 1.15) for _, w, _ in parts]
    total_w = sum(weights) or 1
    shares = [w / total_w for w in weights]
    conv_w = [s * cr for s, (_, _, cr) in zip(shares, parts, strict=True)]
    total_c = sum(conv_w) or 1
    conv_shares = [c / total_c for c in conv_w]

    def ints(total: int, s: list[float]) -> list[int]:
        out = [int(total * x) for x in s]
        out[-1] += total - sum(out)
        return out

    def decs(total: Decimal, s: list[float]) -> list[Decimal]:
        # Round down so the remainder for the last child is never negative.
        out = [Decimal(str(float(total) * x)).quantize(CENT, ROUND_DOWN) for x in s]
        out[-1] += total - sum(out, Decimal(0))
        return out

    # Children that cannot convert must not get the remainder.
    last_converting = max((i for i, c in enumerate(conv_shares) if c > 0), default=len(parts) - 1)
    if last_converting != len(parts) - 1:
        order = [*range(len(parts))]
        order.remove(last_converting)
        order.append(last_converting)
    else:
        order = list(range(len(parts)))
    shares = [shares[i] for i in order]
    conv_shares = [conv_shares[i] for i in order]
    imp = ints(day.impressions, shares)
    clk = ints(day.clicks, shares)
    cost = ints(day.cost_micros, shares)
    conv = decs(day.conversions, conv_shares)
    val = decs(day.conversions_value, conv_shares)
    carts = decs(day.carts, shares)
    out: list[tuple[Any, Day]] = [None] * len(parts)  # type: ignore[list-item]
    for pos, i in enumerate(order):
        out[i] = (
            parts[i][0],
            Day(imp[pos], clk[pos], cost[pos], conv[pos], val[pos], carts[pos]),
        )
    return out


# --- rows -------------------------------------------------------------------------


def entity_rows(owner: dict[str, Any], today: date) -> dict[Any, list[dict[str, Any]]]:
    out: dict[Any, list[dict[str, Any]]] = {
        t.campaigns: [],
        t.ad_groups: [],
        t.ads: [],
        t.keywords: [],
        t.asset_groups: [],
        t.conversion_actions: [],
    }
    for c in CAMPAIGNS:
        out[t.campaigns].append(
            {
                **owner,
                "campaign_id": c.id,
                "name": c.name,
                "status": "PAUSED" if c.paused else "ENABLED",
                "channel_type": c.channel,
                "channel_sub_type": None,
                "bidding_strategy_type": c.bidding,
                "budget_amount_micros": int(c.budget * 1_000_000),
            }
        )
        for ag in c.ad_groups:
            out[t.ad_groups].append(
                {
                    **owner,
                    "ad_group_id": ag.id,
                    "campaign_id": c.id,
                    "name": ag.name,
                    "status": "ENABLED",
                    "type": {
                        "SEARCH": "SEARCH_STANDARD",
                        "SHOPPING": "SHOPPING_PRODUCT_ADS",
                        "DISPLAY": "DISPLAY_STANDARD",
                    }[c.channel],
                }
            )
            ad_id, headlines = ADS[ag.id]
            out[t.ads].append(
                {
                    **owner,
                    "ad_group_id": ag.id,
                    "ad_id": ad_id,
                    "campaign_id": c.id,
                    "name": None,
                    "type": {
                        "SEARCH": "RESPONSIVE_SEARCH_AD",
                        "SHOPPING": "SHOPPING_PRODUCT_AD",
                        "DISPLAY": "RESPONSIVE_DISPLAY_AD",
                    }[c.channel],
                    "status": "ENABLED",
                    "final_urls": ["https://northwind.example/"],
                    "headlines": headlines or None,
                    "descriptions": None,
                }
            )
        for k in c.keywords:
            x = k.extra or {}
            out[t.keywords].append(
                {
                    **owner,
                    "ad_group_id": x["ad_group"],
                    "criterion_id": k.id,
                    "campaign_id": c.id,
                    "text": k.name,
                    "match_type": x["match"],
                    "status": "ENABLED",
                    "negative": False,
                    "quality_score": x.get("qs"),
                }
            )
        for a in c.asset_groups:
            out[t.asset_groups].append(
                {
                    **owner,
                    "asset_group_id": a.id,
                    "campaign_id": c.id,
                    "name": a.name,
                    "status": "ENABLED",
                }
            )
    for cid, name, category, primary in (
        (PURCHASE, "Purchase", "PURCHASE", True),
        (ADD_TO_CART, "Add to cart", "ADD_TO_CART", False),
    ):
        out[t.conversion_actions].append(
            {
                **owner,
                "conversion_action_id": cid,
                "name": name,
                "category": category,
                "type": "WEBPAGE",
                "status": "ENABLED",
                "primary_for_goal": primary,
                "include_in_conversions_metric": primary,
                "counting_type": "MANY_PER_CLICK" if primary else "ONE_PER_CLICK",
                "attribution_model": "GOOGLE_SEARCH_ATTRIBUTION_DATA_DRIVEN",
                "click_through_lookback_window_days": 30,
                "view_through_lookback_window_days": 1,
            }
        )
    return out


def day_rows(owner: dict[str, Any], d: date, today: date) -> dict[Any, list[dict[str, Any]]]:
    """Every daily table's rows for one date."""
    out: dict[Any, list[dict[str, Any]]] = {
        tb: []
        for tb in (
            t.campaign_daily,
            t.conversion_action_daily,
            t.ad_group_daily,
            t.ad_daily,
            t.keyword_daily,
            t.search_term_daily,
            t.campaign_segment_daily,
            t.asset_group_daily,
            t.product_daily,
        )
    }
    for c in CAMPAIGNS:
        day = campaign_day(c, d, today)
        if day is None:
            continue
        base = {**owner, "date": d, "campaign_id": c.id}
        r = _rng("is", c.id, d)
        is_cols: dict[str, Any] = {
            "search_impression_share": None,
            "search_budget_lost_impression_share": None,
            "search_rank_lost_impression_share": None,
        }
        if c.channel == "SEARCH":
            share = 0.92 if c.id == 101 else 0.41
            lost_budget = 0.02 if c.id == 101 else 0.38
            share *= r.uniform(0.95, 1.05)
            is_cols = {
                "search_impression_share": Decimal(str(round(share, 4))),
                "search_budget_lost_impression_share": Decimal(str(round(lost_budget, 4))),
                "search_rank_lost_impression_share": Decimal(
                    str(round(max(0.0, 1 - share - lost_budget), 4))
                ),
            }
        out[t.campaign_daily].append({**base, **day.row(), **is_cols})
        out[t.conversion_action_daily].append(
            {
                **base,
                "conversion_action_id": PURCHASE,
                "conversions": day.conversions,
                "conversions_value": day.conversions_value,
                "all_conversions": day.conversions,
                "all_conversions_value": day.conversions_value,
            }
        )
        out[t.conversion_action_daily].append(
            {
                **base,
                "conversion_action_id": ADD_TO_CART,
                "conversions": Decimal(0),
                "conversions_value": Decimal(0),
                "all_conversions": day.carts,
                "all_conversions_value": Decimal(0),
            }
        )
        for seg_type, dist in (("device", DEVICES), ("country", COUNTRIES), ("hour", HOURS)):
            parts = [(k, w, 1.15 if k == "DESKTOP" else 1.0) for k, w in dist.items()]
            for value, part in split(day, parts, (c.id, d, seg_type)):
                out[t.campaign_segment_daily].append(
                    {**base, "segment_type": seg_type, "segment_value": value, **part.row()}
                )
        ag_days: dict[int, Day] = {}
        if c.ad_groups:
            for ag_id, part in split(
                day, [(a.id, a.weight, a.conv_rate) for a in c.ad_groups], (c.id, d, "ag")
            ):
                ag_days[ag_id] = part
                out[t.ad_group_daily].append({**base, "ad_group_id": ag_id, **part.row()})
                out[t.ad_daily].append(
                    {**base, "ad_group_id": ag_id, "ad_id": ADS[ag_id][0], **part.row()}
                )
        for ag_id, ag_day in ag_days.items():
            kws = [k for k in c.keywords if (k.extra or {}).get("ad_group") == ag_id]
            if kws:
                for k, part in split(
                    ag_day, [(k, k.weight, k.conv_rate) for k in kws], (c.id, d, ag_id, "kw")
                ):
                    out[t.keyword_daily].append(
                        {**base, "ad_group_id": ag_id, "criterion_id": k.id, **part.row()}
                    )
            terms = [s for s in c.search_terms if (s.extra or {}).get("ad_group") == ag_id]
            if terms:
                # Google reports only part of the traffic as search terms.
                shown = split(ag_day, [("shown", 0.8, 1.0), ("hidden", 0.2, 1.0)], (c.id, d, ag_id))
                for s, part in split(
                    shown[0][1], [(s, s.weight, s.conv_rate) for s in terms], (c.id, d, ag_id, "st")
                ):
                    out[t.search_term_daily].append(
                        {
                            **base,
                            "ad_group_id": ag_id,
                            "search_term": s.name,
                            "match_type": s.extra["match"],
                            **part.row(),
                        }  # type: ignore[index]
                    )
        if c.asset_groups:
            for a_id, part in split(
                day, [(a.id, a.weight, a.conv_rate) for a in c.asset_groups], (c.id, d, "asg")
            ):
                out[t.asset_group_daily].append({**base, "asset_group_id": a_id, **part.row()})
        if c.products:
            for p, part in split(
                day, [(p, p.weight, p.conv_rate) for p in c.products], (c.id, d, "prod")
            ):
                out[t.product_daily].append(
                    {
                        **base,
                        "product_item_id": p.extra["id"].lower(),  # type: ignore[index]
                        "product_title": p.name,
                        "product_brand": "Northwind",
                        **part.row(),
                    }
                )
    return out


# --- database ---------------------------------------------------------------------


async def _upsert(session: AsyncSession, table: Any, rows: list[dict[str, Any]]) -> None:
    for i in range(0, len(rows), 2000):
        chunk = rows[i : i + 2000]
        stmt = insert(table).values(chunk)
        await session.execute(stmt.on_conflict_do_nothing())


async def fill(session: AsyncSession, account: AdAccount, now: datetime | None = None) -> int:
    """Add the missing days (up to yesterday) to one sample account. Returns days added."""
    now = now or datetime.now(UTC)
    today = now.astimezone(ZoneInfo(account.time_zone or TIME_ZONE)).date()
    owner = {"workspace_id": account.workspace_id, "ad_account_id": account.id}
    start = dates.daily_start(today, HISTORY_MONTHS)
    last = await session.scalar(
        select(func.max(t.campaign_daily.c.date)).where(
            t.campaign_daily.c.ad_account_id == account.id
        )
    )
    first_new = max(start, last + timedelta(days=1)) if last else start
    # The last 3 days are rewritten: their conversions were still arriving.
    if last:
        first_new = min(first_new, max(start, last - timedelta(days=2)))
    end = today - timedelta(days=1)

    for table, rows in entity_rows(owner, today).items():
        stmt = insert(table).values(rows)
        keys = [c.name for c in table.primary_key.columns]
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=keys,
                set_={k: stmt.excluded[k] for k in rows[0] if k not in keys},
            )
        )

    added = 0
    d = first_new
    batch: dict[Any, list[dict[str, Any]]] = {}
    while d <= end:
        for table, rows in day_rows(owner, d, today).items():
            batch.setdefault(table, []).extend(rows)
        d += timedelta(days=1)
        added += 1
    for table, rows in batch.items():
        if not rows:
            continue
        # Rewrite the days we generated (the recent ones change as they settle).
        await session.execute(
            table.delete().where(
                table.c.ad_account_id == account.id,
                table.c.date >= first_new,
                table.c.date <= end,
            )
        )
        await _upsert(session, table, rows)

    synced = now
    cov = [
        {**owner, "report": r, "first_date": start, "last_date": end, "last_synced_at": synced}
        for r in DAILY_REPORTS
    ] + [
        {**owner, "report": r, "first_date": today, "last_date": today, "last_synced_at": synced}
        for r in ENTITY_REPORTS
    ]
    stmt = insert(t.data_coverage).values(cov)
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=["ad_account_id", "report"],
            set_={
                "first_date": stmt.excluded.first_date,
                "last_date": stmt.excluded.last_date,
                "last_synced_at": stmt.excluded.last_synced_at,
            },
        )
    )
    return added


async def create_for_user(email: str, now: datetime | None = None) -> tuple[uuid.UUID, uuid.UUID]:
    """Give the user with this email a sample organization. Returns (org id, workspace id)."""
    async with system_session() as s:
        user = (
            await s.scalars(select(User).where(func.lower(User.email) == email.strip().lower()))
        ).first()
        if user is None:
            raise SystemExit(f"No user with email {email}. They must sign in once first.")
        org, ws = await tenancy.create_organization(
            s,
            user.id,
            ORG_NAME,
            profile={
                "website": "https://northwind.example",
                "industry": "Retail",
                "business_model": "ecommerce",
                "country": "US",
                "currency": CURRENCY,
                "time_zone": TIME_ZONE,
            },
        )
        integration = Integration(
            id=uuid.uuid4(),
            organization_id=org.id,
            provider=DEMO_PROVIDER,
            status=IntegrationStatus.CONNECTED,
            external_user_email="sample-data@getmatics",
            connected_by=user.id,
            connected_at=now or datetime.now(UTC),
            accounts_refreshed_at=now or datetime.now(UTC),
        )
        s.add(integration)
        await s.flush()
        account = AdAccount(
            id=uuid.uuid4(),
            organization_id=org.id,
            workspace_id=ws.id,
            integration_id=integration.id,
            customer_id=CUSTOMER_ID,
            login_customer_id=CUSTOMER_ID,
            name="Northwind Outdoor (sample data)",
            currency_code=CURRENCY,
            time_zone=TIME_ZONE,
            selected=True,
            history_months=HISTORY_MONTHS,
        )
        s.add(account)
        await s.flush()
        await targets.save(
            s,
            ws.id,
            user.id,
            {
                "objective": "sales",
                "currency": CURRENCY,
                "target_roas": Decimal("4.0"),
                "monthly_budget": Decimal("12000"),
            },
        )
        await fill(s, account, now)
        return org.id, ws.id


async def refresh_all(now: datetime | None = None) -> int:
    """Bring every sample account up to yesterday. Cheap when nothing is missing."""
    async with system_session() as s:
        accounts = (
            await s.scalars(
                select(AdAccount)
                .join(Integration, Integration.id == AdAccount.integration_id)
                .where(Integration.provider == DEMO_PROVIDER, AdAccount.workspace_id.is_not(None))
            )
        ).all()
        for account in accounts:
            await fill(s, account, now)
        return len(accounts)


async def _main(args: argparse.Namespace) -> None:
    from getmatics.db import get_engine

    try:
        if args.command == "create":
            org_id, ws_id = await create_for_user(args.email)
            print(f"Sample organization {org_id}, workspace {ws_id}")
        else:
            print(f"Refreshed {await refresh_all()} sample account(s)")
    finally:
        await get_engine().dispose()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m getmatics.demo_data")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create")
    create.add_argument("--email", required=True)
    sub.add_parser("refresh")
    asyncio.run(_main(parser.parse_args()))


if __name__ == "__main__":
    main()
