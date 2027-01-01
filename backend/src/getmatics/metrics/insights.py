"""Insights: what is working, what is wasting money, and what to do next.

Rule-based and explainable: every flag comes from a fixed threshold in RULES, so the
portal, the MCP tools and a person checking by hand all get the same answer. No model
call is involved.

Two parts:
  gather(session, scope)  reads the figures it needs through the metrics service
  build(inputs)           pure function: figures -> insights (also runnable as
                          `python -m getmatics.metrics.insights < inputs.json`, which the
                          portal's demo server uses so previews show the real rules)

Efficiency means ROAS when the account reports conversion value, otherwise cost per
conversion (lead-generation accounts often track no value).
"""

from __future__ import annotations

import dataclasses
import json
import sys
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.config import get_settings
from getmatics.integrations import service as integrations_service
from getmatics.integrations.google_web.models import KIND_PROVIDER
from getmatics.metrics import goals, quality, sales, service, targets, web, web_insights
from getmatics.sync import dates
from getmatics.sync import tables as t

# --- thresholds (shown to people under "How insights are worked out") ------------

RULES = {
    "min_conversions": 15,  # default sample for a firm conclusion; workspace targets override
    "conversion_lag_days": quality.LATE_CONVERSION_DAYS,
    "zero_conversion_min_share": 0.05,  # a campaign needs >= 5% of spend to be flagged ...
    "zero_conversion_cpa_multiple": 2.0,  # ... and >= 2x the account's cost per conversion
    "zero_conversion_clicks_high": 100,  # clicks without a conversion for high confidence
    "zero_conversion_clicks_medium": 30,
    "low_efficiency_min_share": 0.10,  # low ROAS / high CPA flags need >= 10% of spend
    "low_roas_ratio": 0.5,  # ROAS under half the account's ROAS
    "high_cpa_ratio": 2.0,  # cost per conversion over 2x the account's
    "below_target_ratio": 0.8,  # ROAS under 80% of target (or CPA over target / 0.8)
    "top_min_share": 0.05,
    "top_ratio": 1.2,  # ROAS >= 1.2x the account's (or CPA <= account / 1.2)
    "critical_waste_share": 0.15,  # spend without conversions >= 15% of all spend
    "budget_lost_is": 0.15,  # Search IS lost to budget
    "rank_lost_is": 0.40,  # Search IS lost to ad rank
    "spend_up_pct": 15.0,
    "efficiency_down_pct": 15.0,
    "cpa_up_pct": 25.0,
    "conversions_down_pct": 25.0,
    "cpc_up_pct": 20.0,
    "ctr_down_pct": 20.0,
    "conversion_rate_down_pct": 20.0,
    "trend_min_clicks": 100,
    "trend_min_impressions": 1000,
    "tracking_gap_days": 3,  # last days with spend and no conversions ...
    "tracking_gap_min_daily": 1.0,  # ... after >= 1 conversion a day before them
    "budget_pace_over": 1.1,  # month on pace for > 110% of the monthly budget
    "segment_min_share": 0.10,  # devices, days
    "country_min_share": 0.05,
    "hour_min_share": 0.02,
    "weak_segment_ratio": 0.6,  # segment efficiency under 60% of the account's
    "low_quality_score": 4,
    "low_quality_min_share": 0.02,
}

RULE_TEXT = [
    "Campaigns are judged against your targets when you set them (Insights > Targets), "
    "otherwise against the account's own average, and each insight says which.",
    "Firm conclusions need at least 15 conversions in the period (changeable in Targets). "
    "Below that, insights say there is too little data and never claim a loss.",
    "Recommendations cover enabled campaigns only; paused or removed campaigns with spend "
    "in the period are listed as history.",
    "Spend without conversions is observed spend in the period, not a guaranteed saving. "
    "Spend above the account average (or target) is an estimate.",
    "A campaign is flagged when it took at least 5% of spend and twice the account's cost "
    "per conversion without converting, or at least 10% of spend at under half the "
    "account's ROAS (or over twice its cost per conversion), or misses your target by 20%.",
    "A campaign is a best relative performer when it took at least 5% of spend at 1.2x "
    "or better the account's ROAS (or cost per conversion); with a target, it must meet it.",
    "More budget is suggested only for enabled campaigns with enough conversions that lose "
    "Search impressions to budget, and only meet your target when one is set.",
    "Changes against the previous period are less certain when the period includes the "
    "last 14 days, because Google still records late conversions.",
    "Advice follows each campaign's bidding strategy: Smart Bidding and Performance Max "
    "ignore bid adjustments for devices, locations and hours.",
    "With a store and Google Analytics, a change in sales is split into website visits, "
    "orders per visit and net sales per order. It shows which one moved, not why it moved.",
    "All conversions and values are Google-reported: not verified sales, revenue, customers or profit.",
]

SEVERITY = ["critical", "warning", "opportunity", "info", "good", "none"]
CONFIDENCE = ["high", "medium", "low"]
SOURCE_NOTE = "Google Ads, imported by getmatics (account time zone, Google-reported conversions)"

VALUE_BIDDING = {"TARGET_ROAS", "MAXIMIZE_CONVERSION_VALUE"}
CPA_BIDDING = {"TARGET_CPA", "MAXIMIZE_CONVERSIONS"}
SMART_BIDDING = VALUE_BIDDING | CPA_BIDDING
MANUAL_BIDDING = {"MANUAL_CPC", "ENHANCED_CPC", "MANUAL_CPM", "MANUAL_CPV"}
BIDDING_NAMES = {
    "TARGET_ROAS": "Target ROAS",
    "MAXIMIZE_CONVERSION_VALUE": "Maximize conversion value",
    "TARGET_CPA": "Target CPA",
    "MAXIMIZE_CONVERSIONS": "Maximize conversions",
    "MANUAL_CPC": "Manual CPC",
    "ENHANCED_CPC": "Enhanced CPC",
    "TARGET_SPEND": "Maximize clicks",
    "TARGET_IMPRESSION_SHARE": "Target impression share",
}


# --- data sources (questions light up as these are connected) --------------------

SOURCES: dict[str, dict[str, str]] = {
    "google_ads": {"name": "Google Ads", "hint": "Connect Google Ads"},
    "shopify": {"name": "Shopify", "hint": "Connect Shopify in Integrations"},
    "meta_ads": {"name": "Meta Ads", "hint": "Connect Meta Ads in Integrations"},
    "google_analytics": {
        "name": "Google Analytics",
        "hint": "Connect Google Analytics (coming soon)",
    },
    "search_console": {
        "name": "Google Search Console",
        "hint": "Connect Search Console (coming soon)",
    },
    "product_costs": {
        "name": "Product costs",
        "hint": "Add a cost per item in Shopify, or an average margin in Settings > Your costs",
    },
}


# --- gathering --------------------------------------------------------------------


def _plain(v: Any) -> Any:
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, list | tuple):
        return [_plain(x) for x in v]
    return v


def _rows(env: dict[str, Any]) -> list[dict[str, Any]]:
    return _plain(env["results"])


async def connected_sources(session: AsyncSession, scope: service.Scope) -> list[str]:
    # Ad platforms count as connected when the workspace has accounts on them (their
    # history answers even while a login needs reconnecting).
    out = {a.platform for a in scope.accounts if a.platform in SOURCES}
    if await sales.stores(session, scope.workspace_id):
        out.add("shopify")  # also when disconnected: its history still answers
    for s in await web.sources(session, scope.workspace_id):
        out.add(KIND_PROVIDER[s["kind"]])
    return sorted(out)


def _prev(start: date, end: date) -> tuple[date, date]:
    days = (end - start).days + 1
    pe = start - timedelta(days=1)
    return pe - timedelta(days=days - 1), pe


def _month_back(d: date) -> date:
    """Same day one month earlier (clamped to the month's length)."""
    first = d.replace(day=1)
    prev_last = first - timedelta(days=1)
    return prev_last.replace(day=min(d.day, prev_last.day))


def account_today(scope: service.Scope) -> date:
    """Today in the ad accounts' time zone (the earliest, when they differ), so that
    "yesterday" and "last month" are complete days for every account."""
    days = [dates.account_today(a.time_zone) for a in scope.accounts]
    return min(days) if days else datetime.now(UTC).date()


async def sync_health(
    session: AsyncSession, scope: service.Scope, platform: str | None = None
) -> dict[str, Any]:
    """Failed imports in the last 48 hours and the connection state (with ``platform``,
    of that platform's logins only). Error texts stay out: they can carry details from
    Google that people don't need here."""
    since = datetime.now(UTC) - timedelta(hours=48)
    failed = (
        await session.execute(
            select(t.sync_jobs.c.report)
            .where(
                t.sync_jobs.c.ad_account_id.in_(scope.ids),
                t.sync_jobs.c.status == "failed",
                t.sync_jobs.c.finished_at >= since,
            )
            .distinct()
        )
    ).scalars()
    if platform:
        connection = await integrations_service.accounts_status(session, scope.ids)
    else:
        connection = await integrations_service.workspace_status(session, scope.workspace_id)
    return {
        "failed_reports": sorted(failed),
        "connection": str(connection.value) if connection is not None else None,
    }


async def _any_goal(session: AsyncSession, scope: service.Scope) -> bool:
    return bool((await targets.get(session, scope.workspace_id))["is_set"])


# Goal lines that become insights when they fall behind (budget pace has its own rule).
_GOAL_METRIC = {
    "monthly_leads": "conversions",
    "target_cpl": "cost_per_conversion",
    "monthly_conversions": "conversions",
    "monthly_conversion_value": "conversions_value",
    "monthly_clicks": "clicks",
    "target_cpc": "avg_cpc",
    "growth_pct": "conversions",
}


async def gather(
    session: AsyncSession,
    scope: service.Scope,
    today: date | None = None,
    ad_platforms: list[str] | None = None,
    platform: str | None = None,
) -> dict[str, Any]:
    """Every figure build() needs, as plain JSON-able values. ``ad_platforms`` limits
    the ad spend in the store's blended figures (default: every ad platform).

    ``platform`` says the person picked one ad platform (``scope`` then holds only its
    accounts). The monthly goals and budget are left out: they are set for the whole
    workspace, so one platform's share would look behind (or under budget) wrongly."""
    today = today or account_today(scope)
    yesterday = today - timedelta(days=1)
    ps, pe = _prev(scope.start, scope.end)
    summary = await service.compare(session, scope, ps, pe)
    out: dict[str, Any] = {
        "today": today.isoformat(),
        "targets": _plain(
            targets.for_insights(
                await targets.get(session, scope.workspace_id), summary["currency"]
            )
        ),
        "sync": await sync_health(session, scope, platform),
        "currency": summary["currency"],
        "period": _plain(summary["period"]),
        "previous_period": _plain(summary["previous_period"]),
        "totals": _plain(summary["totals"]),
        "accounts": len(scope.accounts),
        "mixed_currency": summary["totals"] is None and len(summary["results"]) > 1,
        "last_activity": _plain(summary.get("last_activity")),
        "connected": await connected_sources(session, scope),
        "ad_platforms": [platform] if platform else sorted(scope.platforms),
        "platform": platform,
        "data_quality": _plain(summary["data_quality"]),
        "warnings": summary["warnings"],
    }
    if platform:
        out["targets"]["monthly_budget"] = None
    elif out["targets"].get("objective") != "not_set" or await _any_goal(session, scope):
        out["goals"] = _plain(await goals.progress(session, scope))
    out["website"] = _plain(
        await web_insights.gather(session, scope.workspace_id, scope.start, scope.end)
    )
    # Until Google approves the scopes, not everyone can connect these (config.py).
    out["website_open"] = get_settings().google_web_access.strip().lower() == "all"
    if "shopify" in out["connected"]:
        out["store"] = await store_inputs(session, scope, today, ad_platforms)
        if (out["store"] or {}).get("costs_known"):
            out["connected"] = sorted({*out["connected"], "product_costs"})
    if len(scope.platforms) > 1:
        out["platforms"] = []
        for platform in sorted(scope.platforms):
            sub = dataclasses.replace(
                scope, accounts=[a for a in scope.accounts if a.platform == platform]
            )
            env = await service.compare(session, sub, ps, pe)
            out["platforms"].append(
                {
                    "platform": platform,
                    "name": SOURCES[platform]["name"],
                    "currency": env["currency"],
                    "totals": _plain(env["totals"]),
                }
            )
    if summary["totals"] is None:
        return out

    prev_scope = dataclasses.replace(scope, start=ps, end=pe)
    daily: dict[str, dict[str, float]] = {}
    for r in _rows(await service.trend(session, scope, "day")):
        d = daily.setdefault(r["period"], {"cost": 0.0, "conversions": 0.0, "clicks": 0.0})
        for k in d:
            d[k] += _f(r.get(k))
    out["daily"] = [{"date": k, **v} for k, v in sorted(daily.items())]
    rank = service.ranked
    out["campaigns"] = _rows(await rank(session, scope, "campaign", limit=service.MAX_LIMIT))
    out["campaigns_prev"] = _rows(
        await rank(session, prev_scope, "campaign", limit=service.MAX_LIMIT)
    )
    for key, level in (
        ("keywords", "keyword"),
        ("search_terms", "search_term"),
        ("products", "product"),
    ):
        out[key] = _rows(await rank(session, scope, level, limit=service.MAX_LIMIT))
    for key, dim in (
        ("devices", "device"),
        ("countries", "country"),
        ("weekdays", "day_of_week"),
        ("hours", "hour"),
    ):
        out[key] = _rows(await service.breakdown(session, scope, dim))

    # Calendar questions: last month, this month so far, last 7 days.
    async def totals(start: date, end: date) -> dict[str, Any]:
        s, e = _prev(start, end)
        if start.day == 1 and end.day >= 28:  # whole month: compare with whole month
            e = start - timedelta(days=1)
            s = e.replace(day=1)
        env = await service.compare(session, dataclasses.replace(scope, start=start, end=end), s, e)
        return {
            "start": start.isoformat(),
            "end": end.isoformat(),
            "previous_start": s.isoformat(),
            "previous_end": e.isoformat(),
            "totals": _plain(env["totals"]),
        }

    lm_end = yesterday.replace(day=1) - timedelta(days=1)
    mtd_start = yesterday.replace(day=1)
    out["calendar"] = {
        "last_month": await totals(lm_end.replace(day=1), lm_end),
        "last_7_days": await totals(yesterday - timedelta(days=6), yesterday),
    }
    mtd = await totals(mtd_start, yesterday)
    # Compare with the same days of last month, not the days just before.
    prev_s, prev_e = _month_back(mtd_start), _month_back(yesterday)
    env = await service.compare(
        session, dataclasses.replace(scope, start=mtd_start, end=yesterday), prev_s, prev_e
    )
    mtd.update(
        previous_start=prev_s.isoformat(),
        previous_end=prev_e.isoformat(),
        totals=_plain(env["totals"]),
    )
    out["calendar"]["month_to_date"] = mtd
    return out


async def store_inputs(
    session: AsyncSession,
    scope: service.Scope,
    today: date,
    ad_platforms: list[str] | None = None,
) -> dict[str, Any] | None:
    """Shopify figures for the store questions (one currency only; None otherwise)."""
    env = await sales.summary(
        session, scope.workspace_id, scope.start, scope.end, ad_platforms=ad_platforms
    )
    if len(env["currencies"]) != 1:
        return None
    cur = env["currencies"][0]
    ids = [
        r[0]
        for r in (
            await session.execute(
                text("SELECT id FROM shopify_stores WHERE workspace_id = :w"),
                {"w": scope.workspace_id},
            )
        ).all()
    ]
    ws = scope.workspace_id

    async def block(start: date, end: date, ps: date, pe: date) -> dict[str, Any]:
        now = await sales._totals(session, ws, ids, start, end)
        before = await sales._totals(session, ws, ids, ps, pe)
        return _plain(
            {
                "start": start,
                "end": end,
                "previous_start": ps,
                "previous_end": pe,
                "totals": now,
                "previous": before,
            }
        )

    yesterday = today - timedelta(days=1)
    lm_end = yesterday.replace(day=1) - timedelta(days=1)
    lm_start = lm_end.replace(day=1)
    before_lm_end = lm_start - timedelta(days=1)
    mtd_start = yesterday.replace(day=1)
    return {
        "currency": cur["currency"],
        "costs_known": cur["profit"]["status"] == "ok",
        "period": _plain(
            {
                "totals": cur["totals"],
                "previous": cur["previous"],
                "blended": cur["blended"],
                "previous_blended": cur["previous_blended"],
                "profit": cur["profit"],
                "daily": cur.get("daily", []),
                "top_products": cur["top_products"],
                "profitable_products": await sales.top_products(
                    session, ws, ids, scope.start, scope.end, 10, sort="profit"
                ),
            }
        ),
        "last_month": await block(lm_start, lm_end, before_lm_end.replace(day=1), before_lm_end),
        "month_to_date": await block(
            mtd_start, yesterday, _month_back(mtd_start), _month_back(yesterday)
        ),
        "last_7_days": await block(
            yesterday - timedelta(days=6),
            yesterday,
            yesterday - timedelta(days=13),
            yesterday - timedelta(days=7),
        ),
        "warnings": env["warnings"],
    }


async def insights(
    session: AsyncSession,
    scope: service.Scope,
    today: date | None = None,
    platform: str | None = None,
) -> dict[str, Any]:
    """``platform``: the one ad platform the person picked, if any (see gather)."""
    inputs = await gather(session, scope, today, platform=platform)
    result = build(inputs)
    return {
        "workspace": {"id": scope.workspace_id, "name": scope.workspace_name},
        "accounts": [
            {"id": a.customer_id, "name": a.name, "currency": a.currency} for a in scope.accounts
        ],
        "platform": platform,
        "source": service.SOURCE,
        "data_quality": inputs["data_quality"],
        "warnings": inputs["warnings"],
        **result,
    }


FREE_FINDINGS = 3


def basic(result: dict[str, Any]) -> dict[str, Any]:
    """The Free plan's insights: the figures and the most urgent findings, without the
    answered questions. ``limited`` says what was left out."""
    found = [
        (kind, r)
        for kind in ("alerts", "recommendations")
        for r in result[kind]
        if r["severity"] != "none"
    ]
    kept = sorted(found, key=lambda x: _rank(x[1]["severity"]))[:FREE_FINDINGS]
    return {
        **result,
        "alerts": [r for k, r in kept if k == "alerts"],
        "recommendations": [r for k, r in kept if k == "recommendations"],
        "questions": [],  # people ask them with their credits instead
        "limited": {
            "shown": len(kept),
            "hidden": len(found) - len(kept),
            "questions": sum(q["status"] != "unavailable" for q in result["questions"]),
        },
    }


# --- building ---------------------------------------------------------------------

_SYMBOL = {"USD": "$", "EUR": "€", "GBP": "£", "CAD": "CA$", "AUD": "A$", "INR": "₹", "JPY": "¥"}


class _Fmt:
    def __init__(self, currency: str | None):
        self.cur = currency

    def money(self, v: float | None) -> str:
        if v is None:
            return "–"
        sym = _SYMBOL.get(self.cur or "")
        body = f"{v:,.0f}" if abs(v) >= 1000 else f"{v:,.2f}"
        if sym:
            return f"-{sym}{body.lstrip('-')}" if v < 0 else f"{sym}{body}"
        return f"{body} {self.cur or ''}".strip()

    @staticmethod
    def x(v: float | None) -> str:
        return "–" if v is None else f"{v:.2f}x"

    @staticmethod
    def pct(v: float | None, digits: int = 0) -> str:
        return "–" if v is None else f"{v * 100:.{digits}f}%"

    @staticmethod
    def change(p: float | None) -> str:
        return "no earlier data" if p is None else f"{'+' if p >= 0 else ''}{p:.0f}%"

    @staticmethod
    def num(v: float | None) -> str:
        if v is None:
            return "–"
        return f"{v:,.0f}" if abs(v - round(v)) < 0.005 or abs(v) >= 100 else f"{v:,.1f}"


def _vs(p: float | None, label: str) -> str:
    """' (+12% on the month before)', or nothing without earlier data."""
    return "" if p is None else f" ({'+' if p >= 0 else ''}{p:.0f}% {label})"


def _cap(text: str) -> str:
    """Capitalise the first letter only ("ROAS 2x" stays "ROAS 2x")."""
    return text[:1].upper() + text[1:]


def _s(n: float) -> str:
    return "" if abs(n - 1) < 1e-9 else "s"


def _f(v: Any) -> float:
    return float(v or 0)


def _div(a: float, b: float) -> float | None:
    return a / b if b else None


def _cur(t: dict[str, Any] | None, k: str) -> float | None:
    c = (t or {}).get(k)
    return None if c is None or c.get("current") is None else float(c["current"])


def _pct(t: dict[str, Any] | None, k: str) -> float | None:
    c = (t or {}).get(k)
    return None if c is None or c.get("change_pct") is None else float(c["change_pct"])


def _agg(rows: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    """Sum breakdown rows (one per account) by segment and recompute ratios."""
    acc: dict[Any, dict[str, Any]] = {}
    for r in rows:
        k = r.get(key)
        a = acc.setdefault(
            k,
            {
                "segment": k,
                "label": r.get("country_name") or k,
                "cost": 0.0,
                "conversions": 0.0,
                "conversions_value": 0.0,
                "clicks": 0.0,
            },
        )
        for m in ("cost", "conversions", "conversions_value", "clicks"):
            a[m] += _f(r.get(m))
    for a in acc.values():
        a["roas"] = _div(a["conversions_value"], a["cost"])
        a["cost_per_conversion"] = _div(a["cost"], a["conversions"])
        a["value_per_conversion"] = _div(a["conversions_value"], a["conversions"])
    return sorted(acc.values(), key=lambda a: -a["cost"])


def _rank(sev: str) -> int:
    return SEVERITY.index(sev) if sev in SEVERITY else len(SEVERITY)


class _Ctx:
    """Everything the rules and the question answers share."""

    def __init__(self, inp: dict[str, Any]):
        self.inp = inp
        self.fmt = _Fmt(inp.get("currency"))
        t = inp["totals"]
        self.t = t
        self.cost = _cur(t, "cost") or 0.0
        self.conv = _cur(t, "conversions") or 0.0
        self.value = _cur(t, "conversions_value") or 0.0
        self.clicks = _cur(t, "clicks") or 0.0
        self.roas = _div(self.value, self.cost)
        self.cpa = _div(self.cost, self.conv)
        tg = inp.get("targets") or {}
        self.targets = tg
        self.objective = tg.get("objective") or "not_set"
        self.min_conv = int(tg.get("min_conversions") or RULES["min_conversions"])
        # Lead businesses are judged by cost per conversion even when values are set.
        self.use_value = self.value > 0 and self.objective != "leads"
        self.target_roas = tg.get("target_roas") if self.use_value else None
        self.target_cpa = tg.get("target_cpa") if not self.use_value else None
        self.has_target = bool(self.target_roas or self.target_cpa)
        self.basis = "target" if self.has_target else "account_average"
        self.enough = self.conv >= self.min_conv
        self.tracking_missing = self.cost > 0 and self.conv == 0
        self.connected = set(inp.get("connected") or [])
        platforms = inp.get("ad_platforms") or ["google_ads"]
        # How answers name the ad data: "Google Ads", "Meta Ads" or both.
        self.ads = " and ".join(SOURCES[p]["name"] for p in platforms if p in SOURCES)
        self.ads = self.ads or "Google Ads"
        self.reporter = (
            {"google_ads": "Google", "meta_ads": "Meta"}.get(platforms[0], "Google")
            if len(platforms) == 1
            else "the ad platforms"
        )
        period = inp.get("period") or {}
        self.start, self.end = period.get("start"), period.get("end")
        self.lag_days = 0
        if inp.get("today") and self.start and self.end:
            today = date.fromisoformat(inp["today"])
            s, e = date.fromisoformat(self.start), date.fromisoformat(self.end)
            lag_from = today - timedelta(days=RULES["conversion_lag_days"] - 1)
            last = min(e, today - timedelta(days=1))
            self.lag_days = max(0, (last - max(s, lag_from)).days + 1)
        dq = inp.get("data_quality") or {}
        self.coverage_notes = [
            w
            for w in dq.get("warnings") or []
            if "missing" in w or "import" in w or "last synced" in w
        ]

    # efficiency helpers: higher is better for both modes
    def eff(self, cost: float, conv: float, value: float) -> float | None:
        if self.use_value:
            return _div(value, cost)
        cpa = _div(cost, conv)
        return None if cpa is None else 1 / cpa

    @property
    def overall_eff(self) -> float | None:
        return self.eff(self.cost, self.conv, self.value)

    @property
    def target_eff(self) -> float | None:
        if self.target_roas:
            return self.target_roas
        return 1 / self.target_cpa if self.target_cpa else None

    @property
    def benchmark(self) -> float | None:
        """What campaigns are judged against: the target, else the account average."""
        return self.target_eff if self.has_target else self.overall_eff

    @property
    def benchmark_label(self) -> str:
        if self.target_roas:
            return f"your target ROAS {self.fmt.x(self.target_roas)}"
        if self.target_cpa:
            return f"your target cost per conversion {self.fmt.money(self.target_cpa)}"
        return f"the account average ({self.overall_label})"

    @property
    def target_used(self) -> dict[str, Any] | None:
        if self.target_roas:
            return {"name": "target_roas", "label": "Target ROAS", "value": self.target_roas}
        if self.target_cpa:
            return {
                "name": "target_cpa",
                "label": "Target cost per conversion",
                "value": self.target_cpa,
            }
        return None

    def eff_label(self, cost: float, conv: float, value: float) -> str:
        if self.use_value:
            return f"ROAS {self.fmt.x(_div(value, cost))}"
        return f"cost per conversion {self.fmt.money(_div(cost, conv))}"

    @property
    def overall_label(self) -> str:
        return self.eff_label(self.cost, self.conv, self.value)

    def confidence(
        self, conv: float | None = None, clicks: float | None = None, lag: bool = False
    ) -> str:
        """How much the evidence supports a conclusion: conversions for efficiency
        verdicts, clicks without a conversion for zero-conversion verdicts."""
        if conv:
            level = 0 if conv >= 2 * self.min_conv else 1 if conv >= self.min_conv else 2
        elif clicks is not None:
            level = (
                0
                if clicks >= RULES["zero_conversion_clicks_high"]
                else 1
                if clicks >= RULES["zero_conversion_clicks_medium"]
                else 2
            )
        else:
            level = 2
        if self.coverage_notes or (lag and self.lag_days):
            level = min(2, level + 1)
        return CONFIDENCE[level]

    def limitations(self, conv: float | None = None, lag: bool = False) -> list[str]:
        out = []
        if conv is not None and 0 < conv < self.min_conv:
            out.append(
                f"Only {self.fmt.num(conv)} conversion{_s(conv)}: below the minimum of "
                f"{self.min_conv} for a firm conclusion."
            )
        if lag and self.lag_days:
            out.append(
                f"The last {self.lag_days} day{_s(self.lag_days)} of this period may still "
                "gain late conversions."
            )
        if not self.has_target and self.objective != "traffic":
            out.append("Judged against the account average, not a business target.")
        out += self.coverage_notes
        return out


def _record(
    ctx: _Ctx,
    id_: str,
    severity: str,
    title: str,
    explanation: str,
    *,
    action: str | None = None,
    metrics: list[str] | None = None,
    evidence: list[dict[str, Any]] | None = None,
    entity: dict[str, Any] | None = None,
    impact: dict[str, Any] | None = None,
    confidence: str = "medium",
    basis: str = "observed",
    limitations: list[str] | None = None,
    target: dict[str, Any] | None = None,
    link: dict[str, Any] | None = None,
    items: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """One insight with every field the guidelines ask for. Low confidence never
    produces a critical insight."""
    if confidence == "low" and severity == "critical":
        severity = "warning"
    return {
        "id": id_,
        "severity": severity,
        "title": title,
        "detail": explanation,
        "why": explanation,
        "explanation": explanation,
        "action": action,
        "metrics": metrics or [],
        "evidence": evidence or [],
        "entity": entity or {"type": "account", "name": "Selected ad accounts"},
        "period": {"start": ctx.start, "end": ctx.end},
        "impact": impact,
        "source": SOURCE_NOTE,
        "confidence": confidence,
        "basis": basis,
        "target": target,
        "limitations": limitations or [],
        "link": link,
        "items": items or [],
    }


def _observed(ctx: _Ctx, amount: float) -> dict[str, Any]:
    return {
        "kind": "observed_spend",
        "amount": round(amount, 2),
        "text": f"{ctx.fmt.money(amount)} spent in this period without conversions. "
        "Not a guaranteed saving.",
    }


def _estimated(ctx: _Ctx, amount: float) -> dict[str, Any]:
    return {
        "kind": "estimated_excess",
        "amount": round(amount, 2),
        "text": f"About {ctx.fmt.money(amount)} more than {ctx.benchmark_label} needs for "
        "the same result (estimate).",
    }


def _campaign_entity(c: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "campaign",
        "id": c.get("campaign_id"),
        "name": c["campaign"],
        "account": c["account"],
        "status": c.get("status"),
        "bidding_strategy": c.get("bidding_strategy"),
    }


def _classify(ctx: _Ctx) -> list[dict[str, Any]]:
    out = []
    f = ctx.fmt
    prev = {(r["account"], r.get("campaign_id")): r for r in ctx.inp.get("campaigns_prev", [])}
    bench = ctx.benchmark
    for r in ctx.inp.get("campaigns", []):
        cost, conv, value = (
            _f(r.get("cost")),
            _f(r.get("conversions")),
            _f(r.get("conversions_value")),
        )
        if cost <= 0:
            continue
        clicks = _f(r.get("clicks"))
        status = r.get("status") or "UNKNOWN"
        active = status in ("ENABLED", "UNKNOWN")
        share = cost / ctx.cost if ctx.cost else 0
        verdict, issue, label, reasons, wasted = "ok", None, None, [], 0.0
        eff = ctx.eff(cost, conv, value)
        if ctx.tracking_missing:
            verdict = "unknown"
        elif conv == 0:
            floor = max(
                RULES["zero_conversion_min_share"] * ctx.cost,
                RULES["zero_conversion_cpa_multiple"] * (ctx.target_cpa or ctx.cpa or 0),
            )
            if cost >= floor:
                verdict, issue, wasted = "wasting", "no_conversions", cost
                reasons.append(
                    f"Spent {f.money(cost)} ({f.pct(share)} of spend) with no conversions."
                )
        elif ctx.has_target and share >= RULES["top_min_share"] and eff is not None and bench:
            if eff < RULES["below_target_ratio"] * bench:
                verdict, issue = "wasting", "below_target"
                wasted = (
                    max(0.0, cost - value / ctx.target_roas)
                    if ctx.target_roas
                    else max(0.0, cost - conv * (ctx.target_cpa or 0))
                )
                reasons.append(
                    f"{_cap(ctx.eff_label(cost, conv, value))} against "
                    f"{ctx.benchmark_label}, on {f.pct(share)} of spend."
                )
        elif not ctx.has_target and share >= RULES["low_efficiency_min_share"]:
            if ctx.use_value and ctx.roas and (value / cost) < RULES["low_roas_ratio"] * ctx.roas:
                verdict, issue = "wasting", "below_average"
                wasted = max(0.0, cost - value / ctx.roas)
                reasons.append(
                    f"ROAS {f.x(value / cost)} against {f.x(ctx.roas)} for the account, "
                    f"on {f.pct(share)} of spend."
                )
            elif (
                not ctx.use_value and ctx.cpa and (cost / conv) > RULES["high_cpa_ratio"] * ctx.cpa
            ):
                verdict, issue = "wasting", "below_average"
                wasted = max(0.0, cost - conv * ctx.cpa)
                reasons.append(
                    f"Cost per conversion {f.money(cost / conv)} against "
                    f"{f.money(ctx.cpa)} for the account, on {f.pct(share)} of spend."
                )
        if (
            verdict == "ok"
            and conv > 0
            and share >= RULES["top_min_share"]
            and eff is not None
            and bench
            and eff >= (bench if ctx.has_target else RULES["top_ratio"] * bench)
        ):
            verdict = "top"
            label = "Meets your target" if ctx.has_target else "Best relative performer"
            reasons.append(
                f"{_cap(ctx.eff_label(cost, conv, value))} against {ctx.benchmark_label}."
            )
        confidence = (
            ctx.confidence(clicks=clicks) if issue == "no_conversions" else ctx.confidence(conv)
        )
        severity = "none"
        if verdict == "top":
            severity = "good"
        elif verdict == "wasting":
            severity = (
                "critical"
                if issue == "no_conversions" and wasted >= RULES["critical_waste_share"] * ctx.cost
                else "warning"
            )
            if confidence == "low":
                severity = "warning" if issue == "no_conversions" else "info"
        bl = r.get("search_budget_lost_impression_share")
        rl = r.get("search_rank_lost_impression_share")
        budget_limited = (
            bl is not None
            and bl >= RULES["budget_lost_is"]
            and active
            and verdict == "top"
            and conv >= ctx.min_conv
        )
        p = prev.get((r["account"], r.get("campaign_id")), {})
        out.append(
            {
                "account": r["account"],
                "account_name": r.get("account_name"),
                "campaign_id": r.get("campaign_id"),
                "campaign": r.get("campaign") or str(r.get("campaign_id")),
                "channel": r.get("channel"),
                "status": status,
                "active": active,
                "bidding_strategy": r.get("bidding_strategy"),
                "daily_budget": r.get("daily_budget"),
                "cost": cost,
                "clicks": clicks,
                "conversions": conv,
                "conversions_value": value,
                "roas": _div(value, cost),
                "cost_per_conversion": _div(cost, conv),
                "share_of_spend": share,
                "search_budget_lost_impression_share": bl,
                "search_rank_lost_impression_share": rl,
                "previous_cost": _f(p.get("cost")) if p else None,
                "previous_conversions": _f(p.get("conversions")) if p else None,
                "verdict": verdict,
                "issue": issue,
                "label": label,
                "basis": ctx.basis,
                "severity": severity,
                "confidence": confidence,
                "budget_limited": budget_limited,
                "wasted": round(wasted, 2),
                "reasons": reasons,
            }
        )
    out.sort(key=lambda c: -c["cost"])
    return out


def _zero_conv(ctx: _Ctx, rows: list[dict[str, Any]], min_cost: float) -> list[dict[str, Any]]:
    return [
        r
        for r in rows
        if _f(r.get("conversions")) == 0 and _f(r.get("cost")) >= min_cost and _f(r.get("cost")) > 0
    ]


def _weak_segments(ctx: _Ctx, segs: list[dict[str, Any]], min_share: float) -> list[dict[str, Any]]:
    if not ctx.overall_eff or not ctx.cost:
        return []
    out = []
    for s in segs:
        share = s["cost"] / ctx.cost
        if share < min_share:
            continue
        eff = ctx.eff(s["cost"], s["conversions"], s["conversions_value"])
        if eff is None or eff < RULES["weak_segment_ratio"] * ctx.overall_eff:
            out.append({**s, "share": share})
    return out


def _smart_share(campaigns: list[dict[str, Any]]) -> float:
    """Share of enabled campaigns' spend under Smart Bidding or Performance Max."""
    active = [c for c in campaigns if c["active"]]
    total = sum(c["cost"] for c in active)
    smart = sum(
        c["cost"]
        for c in active
        if c.get("bidding_strategy") in SMART_BIDDING or c.get("channel") == "PERFORMANCE_MAX"
    )
    return smart / total if total else 0.0


def _campaign_action(c: dict[str, Any]) -> str:
    """What to review for a campaign below target or average, by its bidding strategy."""
    strategy = c.get("bidding_strategy")
    name = BIDDING_NAMES.get(strategy or "", (strategy or "").replace("_", " ").title())
    if c.get("channel") == "PERFORMANCE_MAX" and strategy not in SMART_BIDDING:
        return (
            "Review its asset groups and listing groups, and consider a target ROAS or target "
            "CPA so it bids less for clicks that don't convert."
        )
    if strategy in VALUE_BIDDING:
        return (
            f"It uses {name}: raise its target ROAS or lower its budget so Google bids "
            "less for low-value clicks. Check its weakest ad groups and products."
        )
    if strategy in CPA_BIDDING:
        return (
            f"It uses {name}: lower its target CPA or its budget so Google bids less for "
            "clicks that don't convert. Check its weakest ad groups."
        )
    if strategy in MANUAL_BIDDING:
        return (
            f"It uses {name}: lower bids on its weakest keywords or ad groups, or lower its budget."
        )
    if strategy:
        return (
            f"It uses {name}, which doesn't bid for conversions: consider a conversion-based "
            "strategy once tracking is reliable, or lower its budget."
        )
    return "Lower its budget or tighten its targeting; check its weakest ad groups and products."


def _alerts(ctx: _Ctx, campaigns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    f, t = ctx.fmt, ctx.t
    alerts: list[dict[str, Any]] = []

    def add(*a, **kw):
        alerts.append(_record(ctx, *a, **kw))

    def has(id_: str) -> bool:
        return any(a["id"] == id_ for a in alerts)

    sync = ctx.inp.get("sync") or {}
    if sync.get("connection") in ("needs_reconnect", "error") or sync.get("failed_reports"):
        reports = sync.get("failed_reports") or []
        add(
            "sync_failed",
            "warning",
            "Data import needs attention",
            (
                f"{ctx.ads} needs to be reconnected, so new data isn't being imported."
                if sync.get("connection") == "needs_reconnect"
                else f"{len(reports)} report{_s(len(reports))} failed to import in the last "
                "48 hours. Recent figures may be missing (missing is not zero)."
                if reports
                else f"{ctx.ads} refused the last import."
            ),
            action=f"Open Integrations and press Sync now, or reconnect {ctx.ads}.",
            evidence=[{"label": "Failed reports", "value": ", ".join(reports)}] if reports else [],
            confidence="high",
            basis="observed",
            link={"tab": "data"},
        )
    if ctx.tracking_missing:
        add(
            "no_conversions",
            "critical",
            "No conversions recorded",
            f"{f.money(ctx.cost)} spent and {ctx.reporter} reports no conversions. Check "
            "that conversion tracking works before judging any campaign.",
            action=(
                "Check conversion tracking in Google Ads (Goals > Conversions)"
                + (" and in Meta Events Manager" if "Meta" in ctx.ads else "")
                + "."
                if "Google" in ctx.ads
                else "Check conversion tracking in Meta Events Manager (pixel and "
                "Conversions API), and which events count in getmatics Integrations."
            ),
            metrics=["conversions", "cost_per_conversion"],
            evidence=[{"label": "Spend", "value": f.money(ctx.cost)}],
            confidence="high",
            basis="observed",
        )
    daily = ctx.inp.get("daily") or []
    gap = RULES["tracking_gap_days"]
    if not ctx.tracking_missing and len(daily) > gap + 6:
        last, before = daily[-gap:], daily[:-gap]
        avg_before = sum(d["conversions"] for d in before) / len(before)
        if (
            all(d["cost"] > 0 and d["conversions"] == 0 for d in last)
            and avg_before >= RULES["tracking_gap_min_daily"]
        ):
            add(
                "tracking_anomaly",
                "warning",
                "Conversions stopped suddenly",
                f"No conversions on the last {gap} days with spend ({last[0]['date']} to "
                f"{last[-1]['date']}), after {f.num(avg_before)} a day before. Tracking may "
                "have broken, or late conversions haven't arrived yet.",
                action="Check that the conversion tags still fire (Goals > Conversions > "
                "Diagnostics) and that the website or form didn't change.",
                metrics=["conversions"],
                evidence=[
                    {"label": d["date"], "value": f"{f.money(d['cost'])}, 0 conv."} for d in last
                ],
                confidence="medium",
                basis="previous_period",
                limitations=["Recent days can still gain late conversions."],
            )

    cost_up = _pct(t, "cost")
    roas_ch = _pct(t, "roas") if ctx.use_value else None
    cpa_ch = _pct(t, "cost_per_conversion")
    eff_down = (roas_ch is not None and roas_ch <= -RULES["efficiency_down_pct"]) or (
        not ctx.use_value and cpa_ch is not None and cpa_ch >= RULES["efficiency_down_pct"]
    )
    trend_conf = ctx.confidence(ctx.conv, lag=True)
    trend_lims = ctx.limitations(ctx.conv, lag=True)
    if cost_up is not None and cost_up >= RULES["spend_up_pct"] and eff_down and ctx.conv > 0:
        what = (
            f"ROAS {f.change(roas_ch)}"
            if ctx.use_value
            else f"cost per conversion {f.change(cpa_ch)}"
        )
        add(
            "spend_up_return_down",
            "critical",
            "Spending more, getting less back",
            f"Spend {f.change(cost_up)} while {what} versus the previous period.",
            action="See which campaigns grew spend in the recommendations.",
            metrics=["cost", "roas" if ctx.use_value else "cost_per_conversion"],
            evidence=[
                {"label": "Spend", "value": f.change(cost_up)},
                {"label": "ROAS" if ctx.use_value else "Cost per conversion", "value": what},
            ],
            confidence=trend_conf,
            basis="previous_period",
            limitations=trend_lims,
            link={"tab": "campaigns"},
        )
    flagged = [c for c in campaigns if c["verdict"] == "wasting"]
    no_conv = [c for c in flagged if c["issue"] == "no_conversions"]
    unconverted = sum(c["cost"] for c in no_conv)
    if unconverted > 0 and ctx.cost:
        share = unconverted / ctx.cost
        paused = [c for c in no_conv if not c["active"]]
        clicks = sum(c["clicks"] for c in no_conv)
        add(
            "spend_without_conversions",
            "critical" if share >= RULES["critical_waste_share"] else "warning",
            f"{f.money(unconverted)} spent without conversions",
            f"{f.pct(share)} of spend went to {len(no_conv)} campaign{_s(len(no_conv))} "
            "that recorded no conversions in this period"
            + (f" ({len(paused)} already paused)." if paused else "."),
            action="Review the campaigns below.",
            metrics=["cost"],
            evidence=[
                {"label": c["campaign"], "value": f.money(c["cost"]), "status": c["status"]}
                for c in no_conv
            ],
            impact=_observed(ctx, unconverted),
            confidence=ctx.confidence(clicks=clicks),
            basis="threshold",
            limitations=[
                f"Conversions {ctx.reporter} records later, or conversions that aren't "
                "tracked, would change this."
            ]
            + ctx.coverage_notes,
            link={"tab": "campaigns", "filter": "zero_conversions"},
        )
    below = [c for c in flagged if c["issue"] in ("below_target", "below_average")]
    excess = sum(c["wasted"] for c in below)
    if below:
        add(
            "below_benchmark",
            "warning" if ctx.enough else "info",
            "Campaigns below your target" if ctx.has_target else "Campaigns well below average",
            f"{len(below)} campaign{_s(len(below))} returned well below {ctx.benchmark_label}.",
            action="Review the campaigns below.",
            metrics=["roas" if ctx.use_value else "cost_per_conversion"],
            evidence=[
                {
                    "label": c["campaign"],
                    "value": ctx.eff_label(c["cost"], c["conversions"], c["conversions_value"]),
                }
                for c in below
            ],
            impact=_estimated(ctx, excess) if excess else None,
            confidence=ctx.confidence(min(c["conversions"] for c in below)),
            basis=ctx.basis,
            target=ctx.target_used,
            limitations=ctx.limitations(min(c["conversions"] for c in below)),
            link={"tab": "campaigns"},
        )

    # Account against target. Without a target, a low ROAS is not a loss: values may
    # not include all revenue, and service businesses often assign low or no values.
    if ctx.target_roas and ctx.roas is not None and ctx.roas < ctx.target_roas:
        add(
            "below_target_roas",
            "warning" if ctx.enough else "info",
            "ROAS is below your target",
            f"ROAS {f.x(ctx.roas)} against your target of {f.x(ctx.target_roas)}.",
            metrics=["roas"],
            evidence=[{"label": "ROAS", "value": f.x(ctx.roas)}],
            confidence=ctx.confidence(ctx.conv),
            basis="target",
            target=ctx.target_used,
            limitations=ctx.limitations(ctx.conv, lag=True),
        )
    elif ctx.target_cpa and ctx.cpa is not None and ctx.cpa > ctx.target_cpa:
        add(
            "above_target_cpa",
            "warning" if ctx.enough else "info",
            "Cost per conversion is above your target",
            f"Cost per conversion {f.money(ctx.cpa)} against your target of "
            f"{f.money(ctx.target_cpa)}.",
            metrics=["cost_per_conversion"],
            evidence=[{"label": "Cost per conversion", "value": f.money(ctx.cpa)}],
            confidence=ctx.confidence(ctx.conv),
            basis="target",
            target=ctx.target_used,
            limitations=ctx.limitations(ctx.conv, lag=True),
        )
    elif not ctx.has_target and ctx.use_value and ctx.roas is not None and ctx.roas < 1:
        add(
            "set_target",
            "info",
            f"Set a target to judge ROAS {f.x(ctx.roas)}",
            f"Each {f.money(1)} spent brought {f.money(ctx.roas)} in "
            f"{ctx.reporter}-reported conversion value. Conversion values may not include all revenue, and lead or "
            "service businesses often use low or no values, so this alone doesn't show "
            "whether the ads are worth it.",
            action="Set your objective and a target ROAS or cost per conversion in Targets.",
            metrics=["roas"],
            evidence=[{"label": "ROAS", "value": f.x(ctx.roas)}],
            confidence=ctx.confidence(ctx.conv),
            basis="observed",
            limitations=ctx.limitations(ctx.conv),
            link={"tab": "settings"},
        )
    if (
        ctx.use_value
        and roas_ch is not None
        and roas_ch <= -RULES["efficiency_down_pct"]
        and not has("spend_up_return_down")
    ):
        add(
            "roas_down",
            "warning",
            "ROAS dropped",
            f"ROAS {f.change(roas_ch)} versus the previous period, to {f.x(ctx.roas)}.",
            metrics=["roas"],
            confidence=trend_conf,
            basis="previous_period",
            limitations=trend_lims,
        )
    if cpa_ch is not None and cpa_ch >= RULES["cpa_up_pct"] and not has("spend_up_return_down"):
        add(
            "cpa_up",
            "warning",
            "Conversions got more expensive",
            f"Cost per conversion {f.change(cpa_ch)} to {f.money(ctx.cpa)}.",
            metrics=["cost_per_conversion"],
            confidence=trend_conf,
            basis="previous_period",
            limitations=trend_lims,
        )
    conv_ch = _pct(t, "conversions")
    if conv_ch is not None and conv_ch <= -RULES["conversions_down_pct"] and ctx.conv > 0:
        add(
            "conversions_down",
            "warning",
            "Conversions fell",
            f"Conversions {f.change(conv_ch)} versus the previous period.",
            metrics=["conversions"],
            confidence=trend_conf,
            basis="previous_period",
            limitations=trend_lims,
        )
    # Volume and price drivers.
    cpc_ch, clicks_ch = _pct(t, "avg_cpc"), _pct(t, "clicks")
    if (
        cpc_ch is not None
        and cpc_ch >= RULES["cpc_up_pct"]
        and ctx.clicks >= RULES["trend_min_clicks"]
    ):
        add(
            "cpc_up",
            "info",
            "Clicks got more expensive",
            f"Average CPC {f.change(cpc_ch)} to {f.money(_cur(t, 'avg_cpc'))}; clicks "
            f"{f.change(clicks_ch)} and spend {f.change(cost_up)}, so "
            + (
                "most of the spend change comes from price, not volume."
                if clicks_ch is None or abs(cpc_ch) >= abs(clicks_ch)
                else "most of the spend change comes from more clicks."
            ),
            action="Check auction insights and new competitors, and whether bids or targets "
            "changed.",
            metrics=["avg_cpc"],
            evidence=[
                {"label": "Avg. CPC", "value": f.change(cpc_ch)},
                {"label": "Clicks", "value": f.change(clicks_ch)},
                {"label": "Spend", "value": f.change(cost_up)},
            ],
            confidence="high" if ctx.clicks >= 10 * RULES["trend_min_clicks"] else "medium",
            basis="previous_period",
        )
    ctr_ch = _pct(t, "ctr")
    if (
        ctr_ch is not None
        and ctr_ch <= -RULES["ctr_down_pct"]
        and (_cur(t, "impressions") or 0) >= RULES["trend_min_impressions"]
    ):
        add(
            "ctr_down",
            "info",
            "Click-through rate fell",
            f"CTR {f.change(ctr_ch)} to {f.pct(_cur(t, 'ctr'), 2)} versus the previous period.",
            action="Review ad copy and assets, and search terms that show ads for less "
            "relevant searches.",
            metrics=["ctr"],
            confidence="medium",
            basis="previous_period",
        )
    cr_ch = _pct(t, "conversion_rate")
    if (
        cr_ch is not None
        and cr_ch <= -RULES["conversion_rate_down_pct"]
        and ctx.clicks >= RULES["trend_min_clicks"]
        and ctx.conv > 0
    ):
        add(
            "conversion_rate_down",
            "warning" if ctx.enough else "info",
            "Conversion rate fell",
            f"Conversion rate {f.change(cr_ch)} to {f.pct(_cur(t, 'conversion_rate'), 1)}.",
            action="Check landing pages, forms and checkout, and whether traffic quality "
            "changed (search terms, placements).",
            metrics=["conversion_rate"],
            confidence=trend_conf,
            basis="previous_period",
            limitations=trend_lims,
        )
    budget = ctx.targets.get("monthly_budget")
    mtd = (ctx.inp.get("calendar") or {}).get("month_to_date") or {}
    if budget and mtd.get("totals") and mtd.get("start") and mtd.get("end"):
        spent = _cur(mtd["totals"], "cost") or 0.0
        s, e = date.fromisoformat(mtd["start"]), date.fromisoformat(mtd["end"])
        days_in = ((s.replace(day=28) + timedelta(days=4)).replace(day=1) - s).days
        pace = spent / ((e - s).days + 1) * days_in
        if pace > RULES["budget_pace_over"] * budget:
            add(
                "budget_pace",
                "warning",
                "On pace to go over the monthly budget",
                f"{f.money(spent)} spent this month so far; at this rate the month ends near "
                f"{f.money(pace)} against your budget of {f.money(budget)}.",
                action="Lower daily budgets on the campaigns that return least.",
                metrics=["cost"],
                confidence="high",
                basis="target",
                target={"name": "monthly_budget", "label": "Monthly budget", "value": budget},
            )
    g = ctx.inp.get("goals") or {}
    for gl in g.get("lines") or []:
        if gl["key"] not in _GOAL_METRIC or gl["state"] not in ("off_track", "at_risk"):
            continue
        fmt = {"money": f.money, "count": f.num, "ratio": f.x, "pct": lambda v: f"{v:.1f}%"}[
            gl["unit"]
        ]
        shown = gl["projected"] if gl["projected"] is not None else gl["actual"]
        when = "on pace for" if gl["projected"] is not None else "at"
        add(
            f"goal_{gl['key']}",
            "warning" if gl["state"] == "off_track" else "info",
            f"Behind your goal: {gl['label'][0].lower()}{gl['label'][1:]}",
            f"Month to date you are {when} {fmt(shown)} against your goal of {fmt(gl['target'])}.",
            action="Review the campaigns that cost most per result, or adjust the goal in "
            "Settings if it no longer fits.",
            metrics=[_GOAL_METRIC[gl["key"]]],
            confidence="medium",
            basis="target",
            target={"name": gl["key"], "label": gl["label"], "value": gl["target"]},
        )
    if ctx.objective == "leads" and g and not g.get("outcomes_mapped"):
        add(
            "map_conversions",
            "info",
            "Tell us which conversions are leads",
            f"Your goal is leads, but {ctx.ads} counts every conversion action the same. "
            "Cost per lead and lead counts stay unavailable until the actions are mapped.",
            action="Map your conversion actions in Settings, Goals.",
            metrics=["conversions"],
            confidence="high",
            basis="target",
        )
    limited = [c for c in campaigns if c["budget_limited"]]
    if limited and ctx.enough:
        names = ", ".join(c["campaign"] for c in limited[:3])
        add(
            "budget_limited",
            "opportunity" if ctx.has_target else "info",
            "Campaigns that meet your target are capped by budget"
            if ctx.has_target
            else "Best relative performers are capped by budget",
            f"{names} {'loses' if len(limited) == 1 else 'lose'} Search impressions to "
            f"budget while returning at or above {ctx.benchmark_label}.",
            action="See the budget recommendation.",
            metrics=["conversions_value" if ctx.use_value else "conversions"],
            confidence=ctx.confidence(min(c["conversions"] for c in limited)),
            basis=ctx.basis,
            target=ctx.target_used,
            limitations=ctx.limitations(),
        )
    alerts.sort(key=lambda a: _rank(a["severity"]))
    return alerts


def _metric_flags(alerts: list[dict[str, Any]]) -> dict[str, dict[str, str]]:
    flags: dict[str, dict[str, str]] = {}
    for a in alerts:
        for m in a["metrics"]:
            if m not in flags or _rank(a["severity"]) < _rank(flags[m]["severity"]):
                flags[m] = {"severity": a["severity"], "reason": a["title"], "alert": a["id"]}
    return flags


def campaign_advice(ctx: _Ctx, c: dict[str, Any]) -> tuple[str, str, dict[str, Any] | None]:
    """Title, action and money at issue for a campaign flagged by _classify."""
    if c["issue"] == "no_conversions":
        where = (
            "search terms"
            if c.get("channel") in (None, "SEARCH")
            else "placements, audiences or listing groups"
        )
        action = (
            f"Check its {where}, landing page and conversion actions. If it still "
            "records no conversions after that, consider pausing it and moving the "
            "budget to a campaign that converts."
        )
        title = f"Fix or pause “{c['campaign']}”"
        impact = _observed(ctx, c["cost"])
    else:
        action = _campaign_action(c)
        title = f"Rein in “{c['campaign']}”"
        impact = _estimated(ctx, c["wasted"]) if c["wasted"] else None
    if c["confidence"] == "low":
        title = f"Review “{c['campaign']}”"
    return title, action, impact


def _recommendations(ctx: _Ctx, campaigns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Reviews to consider. getmatics never changes the account: every action is advice
    for a person to check in Google Ads."""
    f = ctx.fmt
    recs: list[dict[str, Any]] = []

    def add(*a, **kw):
        recs.append(_record(ctx, *a, **kw))

    if ctx.tracking_missing:
        add(
            "check_tracking",
            "critical",
            "Check conversion tracking",
            f"{f.money(ctx.cost)} spent with no conversions recorded anywhere.",
            action=(
                "In Google Ads, open Goals > Conversions and check each primary action "
                "shows recent conversions. Fix tracking before cutting campaigns."
                if "Google" in ctx.ads
                else "In Meta Events Manager, check that your pixel and Conversions API "
                "receive events. Fix tracking before cutting campaigns."
            ),
            confidence="high",
            basis="observed",
        )
        return recs

    for c in [c for c in campaigns if c["verdict"] == "wasting" and c["active"]][:6]:
        title, action, impact = campaign_advice(ctx, c)
        add(
            f"campaign_{c['account']}_{c['campaign_id']}",
            c["severity"],
            title,
            " ".join(c["reasons"]),
            action=action,
            evidence=[
                {"label": "Spend", "value": f.money(c["cost"])},
                {"label": "Clicks", "value": f.num(c["clicks"])},
                {"label": "Conversions", "value": f.num(c["conversions"])},
                {
                    "label": "Bidding",
                    "value": BIDDING_NAMES.get(c.get("bidding_strategy") or "", "Unknown"),
                },
            ],
            entity=_campaign_entity(c),
            impact=impact,
            confidence=c["confidence"],
            basis="threshold" if c["issue"] == "no_conversions" else ctx.basis,
            target=None if c["issue"] == "no_conversions" else ctx.target_used,
            limitations=ctx.limitations(c["conversions"] or None),
            link={"tab": "campaigns", "campaign": c["campaign_id"]},
        )

    limited = [c for c in campaigns if c["budget_limited"]]
    if limited and ctx.enough:
        add(
            "raise_budgets",
            "opportunity" if ctx.has_target else "info",
            "Give campaigns that meet your target more budget"
            if ctx.has_target
            else "Consider more budget for your best relative performers",
            f"These enabled campaigns return at or above {ctx.benchmark_label} with enough "
            "conversions, but lose Search impressions because the budget runs out.",
            action=(
                "Raise their daily budgets step by step and check they still meet the target."
                if ctx.has_target
                else "Set a target first to confirm they are good for your business; if they "
                "are, raise their daily budgets step by step."
            ),
            entity={"type": "campaigns", "name": ", ".join(c["campaign"] for c in limited[:5])},
            impact={
                "kind": "opportunity",
                "amount": None,
                "text": "More conversions at a similar cost, if the budget is the only limit.",
            },
            confidence=ctx.confidence(min(c["conversions"] for c in limited)),
            basis=ctx.basis,
            target=ctx.target_used,
            limitations=ctx.limitations(),
            link={"tab": "campaigns"},
            items=[
                {
                    "label": c["campaign"],
                    "detail": f"{f.pct(c['search_budget_lost_impression_share'])} of "
                    f"impressions lost to budget, {ctx.eff_label(c['cost'], c['conversions'], c['conversions_value'])}",
                }
                for c in limited[:5]
            ],
        )
    rank_lost = [
        c
        for c in campaigns
        if c["active"]
        and (c["search_rank_lost_impression_share"] or 0) >= RULES["rank_lost_is"]
        and c["share_of_spend"] >= RULES["top_min_share"]
    ]
    if rank_lost:
        add(
            "ad_rank",
            "info",
            "Improve ad rank on Search",
            "These campaigns lose many impressions to ad rank (bids and quality).",
            action="Tighten keyword-to-ad relevance, improve landing pages and ad assets, "
            "then review bids or targets.",
            confidence="medium",
            basis="threshold",
            link={"tab": "campaigns"},
            items=[
                {
                    "label": c["campaign"],
                    "detail": f"{f.pct(c['search_rank_lost_impression_share'])} of impressions lost to rank",
                }
                for c in rank_lost[:5]
            ],
        )

    min_cost = ctx.target_cpa or ctx.cpa or 0
    floor = max(min_cost, 0.005 * ctx.cost)

    def zero_conv_rec(id_, key, label_key, title, noun, action, warn_share, link, detail):
        rows = _zero_conv(ctx, ctx.inp.get(key, []), floor)
        if not rows:
            return
        total = sum(_f(r["cost"]) for r in rows)
        clicks = sum(_f(r.get("clicks")) for r in rows)
        add(
            id_,
            "warning" if total >= warn_share * ctx.cost else "info",
            title,
            f"{len(rows)} {noun}{_s(len(rows))} spent {f.money(total)} without converting "
            "(each at least one average conversion's cost).",
            action=action,
            impact=_observed(ctx, total),
            confidence=ctx.confidence(clicks=clicks),
            basis="threshold",
            limitations=[f"Conversions {ctx.reporter} records later would change this."],
            link=link,
            items=[
                {"label": label_key(r), "detail": detail(r)}
                for r in sorted(rows, key=lambda r: -_f(r["cost"]))[:10]
            ],
        )

    zero_conv_rec(
        "negative_keywords",
        "search_terms",
        lambda r: r.get("search_term"),
        "Add negative keywords",
        "search term",
        "Add the irrelevant ones as negative keywords (exact or phrase).",
        0.03,
        {"tab": "reports", "report": "search_terms"},
        lambda r: f"{f.money(_f(r['cost']))}, {f.num(_f(r.get('clicks')))} clicks, 0 conv.",
    )
    zero_conv_rec(
        "pause_keywords",
        "keywords",
        lambda r: r.get("keyword"),
        "Review keywords that don't convert",
        "keyword",
        "Pause them, or lower their bids (manual bidding) and tighten the match type.",
        0.05,
        {"tab": "reports", "report": "keywords"},
        lambda r: (
            f"{(r.get('match_type') or '').title()} · {r.get('campaign') or ''} · {f.money(_f(r['cost']))}"
        ),
    )
    low_qs = [
        r
        for r in ctx.inp.get("keywords", [])
        if r.get("quality_score") is not None
        and r["quality_score"] <= RULES["low_quality_score"]
        and _f(r.get("cost")) >= RULES["low_quality_min_share"] * ctx.cost
    ]
    if low_qs:
        add(
            "quality_score",
            "info",
            "Raise Quality Score on costly keywords",
            f"{len(low_qs)} keyword{_s(len(low_qs))} with Quality Score "
            f"{RULES['low_quality_score']} or less take a real share of spend; low scores "
            "raise what you pay per click.",
            action="Write ads that repeat the keyword and send clicks to the most relevant page.",
            confidence="medium",
            basis="threshold",
            link={"tab": "reports", "report": "keywords"},
            items=[
                {
                    "label": r.get("keyword"),
                    "detail": f"QS {r['quality_score']} · {f.money(_f(r['cost']))}",
                }
                for r in low_qs[:10]
            ],
        )
    zero_conv_rec(
        "products",
        "products",
        lambda r: r.get("product_title") or r.get("product_item_id"),
        "Review products that get clicks but no conversions",
        "product",
        "Exclude them or move them to a low-budget listing group; check price and stock.",
        0.05,
        {"tab": "reports", "report": "products"},
        lambda r: f.money(_f(r["cost"])),
    )

    smart = _smart_share(campaigns) >= 0.5
    for key, label, min_share, manual_how, smart_how in (
        (
            "devices",
            "device",
            RULES["segment_min_share"],
            "Lower its bid adjustment, or review the landing page on that device.",
            "Most spend uses Smart Bidding or Performance Max, which set bids per auction "
            "and ignore device bid adjustments (only -100% excludes a device). Review the "
            "landing page on that device before excluding it.",
        ),
        (
            "countries",
            "country",
            RULES["country_min_share"],
            "Lower its location bid adjustment or exclude it, unless it is a market you are "
            "building.",
            "Most spend uses Smart Bidding or Performance Max, which ignore location bid "
            "adjustments. Exclude the location only if it isn't a market you serve.",
        ),
        (
            "weekdays",
            "day",
            RULES["segment_min_share"],
            "Use an ad schedule bid adjustment to bid less on it.",
            "Smart Bidding ignores ad-schedule bid adjustments; the ad schedule can only "
            "stop ads on that day. Do that only if it never brings conversions for you.",
        ),
    ):
        weak = _weak_segments(ctx, _agg(ctx.inp.get(key, []), "segment"), min_share)
        if not weak:
            continue
        add(
            f"weak_{key}",
            "info",
            f"Spend less where it returns least ({label})",
            "Below 60% of the account's efficiency on a real share of spend.",
            action=smart_how if smart else manual_how,
            confidence=ctx.confidence(min(s["conversions"] for s in weak) or None, lag=False)
            if ctx.enough
            else "low",
            basis="account_average",
            limitations=ctx.limitations(ctx.conv),
            link={"tab": "reports", "report": key},
            items=[
                {
                    "label": str(s["label"]).title() if key == "devices" else str(s["label"]),
                    "detail": f"{f.pct(s['share'])} of spend, {ctx.eff_label(s['cost'], s['conversions'], s['conversions_value'])}",
                }
                for s in weak[:5]
            ],
        )
    hours = _weak_segments(ctx, _agg(ctx.inp.get("hours", []), "segment"), RULES["hour_min_share"])
    if len(hours) >= 3:
        add(
            "weak_hours",
            "info",
            "Bid less at the hours that rarely convert",
            f"{len(hours)} hours of the day return under 60% of the account average.",
            action=(
                "Smart Bidding already adjusts bids by time of day and ignores ad-schedule "
                "bid adjustments. Limit the ad schedule only for hours that never bring "
                "conversions for you."
                if smart
                else "Add an ad schedule with lower bids for these hours (account time zone)."
            ),
            confidence="medium" if ctx.enough else "low",
            basis="account_average",
            limitations=ctx.limitations(ctx.conv),
            link={"tab": "reports", "report": "hours"},
            items=[
                {
                    "label": f"{int(s['segment']):02d}:00",
                    "detail": f"{f.pct(s['share'])} of spend, {ctx.eff_label(s['cost'], s['conversions'], s['conversions_value'])}",
                }
                for s in sorted(hours, key=lambda s: int(s["segment"]))
            ],
        )

    grew = [
        c
        for c in campaigns
        if c["previous_cost"] is not None and c["cost"] - c["previous_cost"] > 0
    ]
    cost_up = _pct(ctx.t, "cost")
    eff_ch = _pct(ctx.t, "roas") if ctx.use_value else _pct(ctx.t, "cost_per_conversion")
    eff_bad = eff_ch is not None and (
        eff_ch <= -RULES["efficiency_down_pct"]
        if ctx.use_value
        else eff_ch >= RULES["efficiency_down_pct"]
    )
    if cost_up is not None and cost_up >= RULES["spend_up_pct"] and eff_bad and grew:
        grew.sort(key=lambda c: -(c["cost"] - c["previous_cost"]))
        add(
            "investigate_growth",
            "critical",
            "Find where the extra spend went",
            f"Spend {f.change(cost_up)} but efficiency fell versus the previous period.",
            action="Check these campaigns' budgets, bid strategy changes and new search terms.",
            confidence=ctx.confidence(ctx.conv, lag=True),
            basis="previous_period",
            limitations=ctx.limitations(ctx.conv, lag=True),
            link={"tab": "campaigns"},
            items=[
                {
                    "label": c["campaign"],
                    "detail": f"spend {f.money(c['previous_cost'])} → {f.money(c['cost'])}, "
                    f"{ctx.eff_label(c['cost'], c['conversions'], c['conversions_value'])}",
                }
                for c in grew[:5]
            ],
        )
    recs.sort(key=lambda r: (_rank(r["severity"]), -((r["impact"] or {}).get("amount") or 0)))
    return recs


# --- questions --------------------------------------------------------------------

Q = dict[str, Any]


def _q(
    id_: str,
    section: str,
    question: str,
    requires: list[str],
    complete_with: list[str] | None = None,
) -> Q:
    return {
        "id": id_,
        "section": section,
        "question": question,
        "requires": requires,
        "complete_with": complete_with or [],
    }


# id | section | question | requires | complete_with (makes a partial answer complete)
_QUESTION_TABLE = """
sales_last_month | Sales and revenue | How much did my Shopify store sell last month? | shopify |
sales_vs_last_month | Sales and revenue | Compare this month's sales with last month. | shopify |
aov | Sales and revenue | What is my average order value? | shopify |
best_sales_day | Sales and revenue | Which day generated the highest sales? | shopify |
net_revenue | Sales and revenue | How much revenue did I generate after discounts and returns? | shopify |
sales_change_reason | Sales and revenue | Why did my sales change? | shopify google_analytics |
best_sellers | Sales and revenue | What are my best-selling products? | shopify |
gads_spend_last_month | Advertising performance | How much did I spend on ads last month? | google_ads |
top_conversion_campaigns | Advertising performance | Which campaigns generated the most conversions? | google_ads |
cac | Advertising performance | What is my customer acquisition cost? | shopify |
converting_keywords | Advertising performance | Which keywords generate the most conversions? | google_ads |
wasting_campaigns | Advertising performance | Which campaigns are wasting advertising budget? | google_ads |
google_vs_meta | Advertising performance | Compare Google Ads and Meta Ads performance. | google_ads meta_ads |
profit | Business profitability | How much estimated profit did my business generate? | shopify product_costs |
margin | Business profitability | What is my profit margin? | shopify product_costs |
ad_spend_total | Business profitability | How much did I spend on advertising? | google_ads | meta_ads
profitable_products | Business profitability | Which products are most profitable? | shopify product_costs |
profit_vs_last_month | Business profitability | Is my business more profitable than last month? | shopify product_costs |
top_countries | Customer and audience | Which countries generate the most conversions? | google_ads | shopify
returning_customers | Customer and audience | How many customers are returning customers? | shopify |
mobile_sales | Customer and audience | How many conversions came from mobile devices? | google_ads | shopify
best_segments | Customer and audience | Which audience segments perform best? | google_ads | meta_ads
region_aov | Customer and audience | Which regions have the highest value per conversion? | google_ads | shopify
website_traffic | SEO and organic | How many people visited my website? | google_analytics |
traffic_sources | SEO and organic | Where do my website visitors come from? | google_analytics |
organic_traffic | SEO and organic | How much organic traffic did my website receive? | search_console |
organic_keywords | SEO and organic | Which keywords generate the most organic clicks? | search_console |
landing_pages | SEO and organic | Which landing pages perform best? | google_analytics |
organic_trend | SEO and organic | Is my organic traffic increasing? | search_console |
organic_revenue | SEO and organic | How much revenue is attributed to organic traffic? | google_analytics |
weekly_report | Business reporting | Generate my weekly business performance report. | google_ads | shopify
month_changes | Business reporting | Summarize the most important changes this month. | google_ads | shopify
biggest_problems | Business reporting | Identify the biggest business performance problems. | google_ads | shopify
compare_periods | Business reporting | Compare the last two reporting periods. | google_ads | shopify
investigate | Business reporting | What should I investigate to improve business performance? | google_ads | shopify
"""

QUESTIONS: list[Q] = [
    _q(i, s, q, r.split(), c.split())
    for i, s, q, r, c in (
        [part.strip() for part in line.split("|")] for line in _QUESTION_TABLE.strip().splitlines()
    )
]


def _period_sentence(ctx: _Ctx, block: dict[str, Any], label: str) -> tuple[str, list]:
    f = ctx.fmt
    t = block.get("totals")
    if not t or not _cur(t, "cost"):
        return f"No {ctx.ads} spend recorded {label} ({block['start']} to {block['end']}).", []
    cost = _cur(t, "cost")
    details = [
        {"label": "Spend", "value": f.money(cost), "change": _pct(t, "cost")},
        {
            "label": "Conversions",
            "value": f.num(_cur(t, "conversions")),
            "change": _pct(t, "conversions"),
        },
    ]
    if ctx.use_value:
        details += [
            {
                "label": "Conv. value",
                "value": f.money(_cur(t, "conversions_value")),
                "change": _pct(t, "conversions_value"),
            },
            {"label": "ROAS", "value": f.x(_cur(t, "roas")), "change": _pct(t, "roas")},
        ]
    else:
        details.append(
            {
                "label": "Cost / conv.",
                "value": f.money(_cur(t, "cost_per_conversion")),
                "change": _pct(t, "cost_per_conversion"),
            }
        )
    return "", details


def _answer(
    q: Q, ctx: _Ctx, camps: list[dict], alerts: list[dict], recs: list[dict]
) -> dict[str, Any]:
    """(answer, details, priority) for one question, using Google Ads data only."""
    f, inp = ctx.fmt, ctx.inp
    cal = inp.get("calendar", {})
    qid = q["id"]
    ans, details, prio = "", [], "info"

    def worst(items: list[dict]) -> str:
        return min((i["severity"] for i in items), key=_rank, default="good")

    if qid == "gads_spend_last_month":
        b = cal.get("last_month")
        if b:
            empty, details = _period_sentence(ctx, b, "last month")
            t = b["totals"]
            ans = empty or (
                f"{f.money(_cur(t, 'cost'))} on {ctx.ads} from {b['start']} to {b['end']}"
                f"{_vs(_pct(t, 'cost'), 'on the month before')}."
            )
    elif qid == "google_vs_meta":
        lines = []
        for p in ctx.inp.get("platforms") or []:
            pt, pf = p.get("totals"), _Fmt(p.get("currency"))
            if not pt:
                lines.append(f"{p['name']}: amounts are in several currencies, see Advertising.")
                continue
            cost, conv = _cur(pt, "cost") or 0.0, _cur(pt, "conversions") or 0.0
            value = _cur(pt, "conversions_value") or 0.0
            eff = (
                f"ROAS {pf.x(_div(value, cost))}"
                if value > 0 and ctx.use_value
                else f"{pf.money(_div(cost, conv))} per conversion"
                if conv
                else "no conversions"
            )
            lines.append(f"{p['name']}: {pf.money(cost)} spend, {pf.num(conv)} conversions, {eff}")
            details.append(
                {"label": f"{p['name']} spend", "value": pf.money(cost), "change": _pct(pt, "cost")}
            )
            details.append({"label": f"{p['name']} result", "value": eff})
        if lines:
            ans = (
                "; ".join(lines)
                + ". Each platform credits conversions its own way, so one sale can be "
                "counted by both: compare them, don't add them up."
            )
    elif qid == "ad_spend_total":
        ans = f"{f.money(ctx.cost)} on {ctx.ads} in the selected period."
        if ctx.conv:
            ans += f" It brought {f.num(ctx.conv)} conversions" + (
                f" worth {f.money(ctx.value)} (ROAS {f.x(ctx.roas)})." if ctx.use_value else "."
            )
        details = [{"label": ctx.ads, "value": f.money(ctx.cost), "change": _pct(ctx.t, "cost")}]
    elif qid == "top_conversion_campaigns":
        top = sorted([c for c in camps if c["conversions"] > 0], key=lambda c: -c["conversions"])[
            :5
        ]
        if top:
            share = _div(top[0]["conversions"], ctx.conv) or 0
            ans = (
                f"“{top[0]['campaign']}” led with {f.num(top[0]['conversions'])} conversions "
                f"({f.pct(share)} of all)."
            )
            details = [
                {
                    "label": c["campaign"],
                    "value": f"{f.num(c['conversions'])} conv.",
                    "sub": ctx.eff_label(c["cost"], c["conversions"], c["conversions_value"]),
                }
                for c in top
            ]
            prio = "good"
        else:
            ans, prio = (
                "No campaign recorded a conversion in this period.",
                "critical" if ctx.cost else "info",
            )
    elif qid == "converting_keywords":
        kws = sorted(
            [k for k in inp.get("keywords", []) if _f(k.get("conversions")) > 0],
            key=lambda k: -_f(k.get("conversions")),
        )[:8]
        if kws:
            ans = f"{len(kws)} keyword{'s' if len(kws) != 1 else ''} below brought the most conversions; “{kws[0].get('keyword')}” led."
            details = [
                {
                    "label": k.get("keyword"),
                    "value": f"{f.num(_f(k['conversions']))} conv.",
                    "sub": f"{(k.get('match_type') or '').title()} · {f.money(_f(k['cost']))}",
                }
                for k in kws
            ]
            prio = "good"
        else:
            ans = "No keyword recorded a conversion in this period (Performance Max and Shopping don't use keywords)."
        if any(r["id"] == "pause_keywords" for r in recs):
            prio = next(r["severity"] for r in recs if r["id"] == "pause_keywords")
            ans += " Some keywords spend without converting: see the recommendations."
    elif qid == "wasting_campaigns":
        bad = [c for c in camps if c["verdict"] == "wasting"]
        if ctx.tracking_missing:
            ans, prio = (
                "No conversions are recorded at all, so check tracking first: every campaign would look like waste.",
                "critical",
            )
        elif bad:
            observed = sum(c["cost"] for c in bad if c["issue"] == "no_conversions")
            excess = sum(c["wasted"] for c in bad if c["issue"] != "no_conversions")
            parts = []
            if observed:
                parts.append(f"{f.money(observed)} spent without conversions")
            if excess:
                parts.append(f"about {f.money(excess)} above {ctx.benchmark_label} (estimate)")
            ans = (
                f"{len(bad)} campaign{'s' if len(bad) != 1 else ''}: "
                + " and ".join(parts)
                + ". Past spend, not a guaranteed saving."
            )
            details = [
                {
                    "label": c["campaign"],
                    "value": f.money(c["wasted"]),
                    "sub": " ".join(c["reasons"]),
                    "severity": c["severity"],
                }
                for c in bad
            ]
            prio = worst(bad)
            # Same urgency as the account-level waste alert (waste summed over campaigns).
            prio = worst([*bad, *[x for x in alerts if x["id"] == "spend_without_conversions"]])
        else:
            ans, prio = (
                "No campaign crossed the configured thresholds in this period. That is not "
                "proof that no spend is wasted.",
                "good",
            )
    elif qid == "top_countries":
        rows = [s for s in _agg(inp.get("countries", []), "segment") if s["conversions"] > 0]
        rows.sort(key=lambda s: -(s["conversions_value"] if ctx.use_value else s["conversions"]))
        if rows:
            r0 = rows[0]
            ans = f"{r0['label']} leads with {f.num(r0['conversions'])} conversions" + (
                f" worth {f.money(r0['conversions_value'])}." if ctx.use_value else "."
            )
            details = [
                {
                    "label": s["label"],
                    "value": f.money(s["conversions_value"])
                    if ctx.use_value
                    else f"{f.num(s['conversions'])} conv.",
                    "sub": f"spend {f.money(s['cost'])}, {ctx.eff_label(s['cost'], s['conversions'], s['conversions_value'])}",
                }
                for s in rows[:6]
            ]
            weak = _weak_segments(
                ctx, _agg(inp.get("countries", []), "segment"), RULES["country_min_share"]
            )
            prio = "warning" if weak else "info"
            if weak:
                ans += f" {', '.join(str(w['label']) for w in weak[:3])} return{'s' if len(weak) == 1 else ''} well below average."
        else:
            ans = "No country data with conversions for this period yet."
    elif qid == "mobile_sales":
        devs = _agg(inp.get("devices", []), "segment")
        mob = next((d for d in devs if d["segment"] == "MOBILE"), None)
        if mob and ctx.conv:
            share = mob["conversions"] / ctx.conv
            ans = (
                f"{f.num(mob['conversions'])} conversion{_s(mob['conversions'])} ({f.pct(share)}) came from mobile phones"
                + (f", worth {f.money(mob['conversions_value'])}." if ctx.use_value else ".")
            )
            details = [
                {
                    "label": str(d["segment"]).title(),
                    "value": f"{f.num(d['conversions'])} conv.",
                    "sub": f"spend {f.money(d['cost'])}, {ctx.eff_label(d['cost'], d['conversions'], d['conversions_value'])}",
                }
                for d in devs
            ]
            if any(
                w["segment"] == "MOBILE"
                for w in _weak_segments(ctx, devs, RULES["segment_min_share"])
            ):
                prio = "warning"
                ans += " Mobile returns well below the account average."
        else:
            ans = "No device data with conversions for this period yet."
    elif qid == "best_segments":
        parts = []
        for key, name in (("devices", "device"), ("countries", "country"), ("weekdays", "day")):
            segs = [
                s
                for s in _agg(inp.get(key, []), "segment")
                if ctx.cost and s["cost"] / ctx.cost >= 0.05 and s["conversions"] > 0
            ]
            segs.sort(
                key=lambda s: -(ctx.eff(s["cost"], s["conversions"], s["conversions_value"]) or 0)
            )
            if segs:
                s = segs[0]
                label = str(s["label"]).title() if key == "devices" else str(s["label"])
                parts.append(
                    {
                        "label": f"Best {name}",
                        "value": label,
                        "sub": ctx.eff_label(s["cost"], s["conversions"], s["conversions_value"]),
                    }
                )
        details = parts
        ans = (
            f"Best by efficiency among segments {ctx.ads} reports: "
            + ", ".join(f"{p['value']} ({p['label'].lower()[5:]})" for p in parts)
            + ". Audience lists (age, interests) aren't imported yet."
            if parts
            else "Not enough segment data in this period."
        )
    elif qid == "region_aov":
        rows = [
            s
            for s in _agg(inp.get("countries", []), "segment")
            if s["conversions"] >= 1 and s["value_per_conversion"]
        ]
        rows.sort(key=lambda s: -(s["value_per_conversion"] or 0))
        if ctx.use_value and rows:
            ans = f"{rows[0]['label']} has the highest value per conversion, {f.money(rows[0]['value_per_conversion'])}. With Shopify this becomes true order value."
            details = [
                {
                    "label": s["label"],
                    "value": f.money(s["value_per_conversion"]),
                    "sub": f"{f.num(s['conversions'])} conv.",
                }
                for s in rows[:6]
            ]
        else:
            ans = "Needs conversion values by country; none recorded in this period."
    elif qid in ("weekly_report", "compare_periods", "month_changes"):
        block = (
            cal.get("last_7_days")
            if qid == "weekly_report"
            else cal.get("month_to_date")
            if qid == "month_changes"
            else {
                "start": inp["period"]["start"],
                "end": inp["period"]["end"],
                "previous_start": inp["previous_period"]["start"],
                "previous_end": inp["previous_period"]["end"],
                "totals": ctx.t,
            }
        )
        if block:
            empty, details = _period_sentence(ctx, block, "in this period")
            t = block["totals"]
            if empty:
                ans = empty
            else:
                eff_key = "roas" if ctx.use_value else "cost_per_conversion"
                if _pct(t, "cost") is None:
                    ans = (
                        f"{block['start']} to {block['end']}: spend {f.money(_cur(t, 'cost'))}, "
                        f"{f.num(_cur(t, 'conversions'))} conversions. No data from "
                        f"{block['previous_start']} to {block['previous_end']} to compare with."
                    )
                else:
                    ans = (
                        f"{block['start']} to {block['end']} against {block['previous_start']} to "
                        f"{block['previous_end']}: spend {f.change(_pct(t, 'cost'))}, conversions "
                        f"{f.change(_pct(t, 'conversions'))}, "
                        + (
                            f"ROAS {f.change(_pct(t, 'roas'))}."
                            if ctx.use_value
                            else f"cost per conversion {f.change(_pct(t, 'cost_per_conversion'))}."
                        )
                    )
                cost_ch, eff_ch = _pct(t, "cost"), _pct(t, eff_key)
                bad = eff_ch is not None and (
                    eff_ch <= -RULES["efficiency_down_pct"]
                    if ctx.use_value
                    else eff_ch >= RULES["efficiency_down_pct"]
                )
                if bad and cost_ch is not None and cost_ch >= RULES["spend_up_pct"]:
                    prio = "critical"
                elif bad:
                    prio = "warning"
                if qid == "month_changes":
                    moves = sorted(
                        [c for c in camps if c["previous_cost"] is not None],
                        key=lambda c: -abs(c["cost"] - c["previous_cost"]),
                    )[:3]
                    if moves:
                        ans += (
                            " Biggest campaign moves in the selected period: "
                            + "; ".join(
                                f"{c['campaign']} {f.money(c['previous_cost'])} → {f.money(c['cost'])}"
                                for c in moves
                            )
                            + "."
                        )
                if qid == "weekly_report" and alerts:
                    ans += f" Top issue: {alerts[0]['title'].lower()}."
    elif qid == "biggest_problems":
        probs = [a for a in alerts if a["severity"] in ("critical", "warning")]
        if probs:
            ans = f"{len(probs)} problem{'s' if len(probs) != 1 else ''}, most urgent first."
            details = [
                {"label": a["title"], "value": "", "sub": a["detail"], "severity": a["severity"]}
                for a in probs
            ]
            prio = worst(probs)
        else:
            ans, prio = "No problems cross the alert thresholds in this period.", "good"
    elif qid == "investigate":
        top = recs[:5]
        if top:
            ans = f"Start here: {top[0]['title']}. {len(recs)} recommendation{'s' if len(recs) != 1 else ''} in total, most urgent first."
            details = [
                {
                    "label": r["title"],
                    "value": f.money(r["impact"]["amount"])
                    if (r["impact"] or {}).get("amount")
                    else "",
                    "sub": r["action"],
                    "severity": r["severity"],
                }
                for r in top
            ]
            prio = worst(top)
            if prio in ("opportunity", "info"):
                prio = "info"
        else:
            ans, prio = "Nothing stands out: performance is within the normal ranges.", "good"
    return {"answer": ans, "details": details, "priority": prio}


# Questions answered from the store (Shopify). Business reports get a store line.
STORE_ANSWERED = {
    "sales_last_month",
    "sales_vs_last_month",
    "aov",
    "best_sales_day",
    "net_revenue",
    "best_sellers",
    "cac",
    "profit",
    "margin",
    "profitable_products",
    "profit_vs_last_month",
    "returning_customers",
}
# Profit lines that come from the owner's own costs (metrics/profit.py).
OWNER_COSTS = {
    "shipping_income": "Shipping paid by customers",
    "shipping_cost": "Courier cost",
    "payment_fees": "Payment fees",
    "fixed_costs": "Fixed monthly costs",
}
STORE_COMPLETES = {"weekly_report", "month_changes", "compare_periods"}


def _chg(now: float | None, before: float | None) -> float | None:
    if now is None or not before:
        return None
    return (now - before) / abs(before) * 100


def _store_line(f: _Fmt, b: dict[str, Any]) -> str:
    t, p = b["totals"], b["previous"]
    return (
        f"Store: {f.money(t['net_sales'])} net sales from {f.num(t['orders'])} orders "
        f"({f.change(_chg(t['net_sales'], p['net_sales']))} vs {b['previous_start']} to "
        f"{b['previous_end']})."
    )


def _store_answer(q: Q, ctx: _Ctx) -> dict[str, Any]:
    store = ctx.inp.get("store")
    qid = q["id"]
    if not store:
        return {"answer": "", "details": [], "priority": "info"}
    f = _Fmt(store["currency"])
    per = store["period"]
    t, prev, bl = per["totals"], per["previous"], per["blended"]
    ans, details, prio = "", [], "info"

    def money_row(label, key, src=t, before=prev):
        return {
            "label": label,
            "value": f.money(src[key]),
            "change": _chg(src[key], before[key]) if before else None,
        }

    if qid == "sales_last_month":
        b = store["last_month"]
        lt, lp = b["totals"], b["previous"]
        ans = (
            f"{f.money(lt['net_sales'])} net sales from {f.num(lt['orders'])} orders "
            f"({b['start']} to {b['end']})"
            f"{_vs(_chg(lt['net_sales'], lp['net_sales']), 'on the month before')}."
        )
        details = [
            money_row("Net sales", "net_sales", lt, lp),
            {
                "label": "Orders",
                "value": f.num(lt["orders"]),
                "change": _chg(lt["orders"], lp["orders"]),
            },
            money_row("Average order", "average_order_value", lt, lp),
        ]
    elif qid == "sales_vs_last_month":
        b = store["month_to_date"]
        mt, mp = b["totals"], b["previous"]
        ch = _chg(mt["net_sales"], mp["net_sales"])
        ans = (
            f"This month so far ({b['start']} to {b['end']}): {f.money(mt['net_sales'])} net "
            f"sales from {f.num(mt['orders'])} orders, against {f.money(mp['net_sales'])} in the same "
            f"days of last month ({f.change(ch)})."
        )
        details = [
            money_row("Net sales", "net_sales", mt, mp),
            {
                "label": "Orders",
                "value": f.num(mt["orders"]),
                "change": _chg(mt["orders"], mp["orders"]),
            },
        ]
        if ch is not None:
            prio = "good" if ch >= 0 else "warning" if ch > -20 else "critical"
    elif qid == "aov":
        if t["orders"]:
            ans = (
                f"{f.money(t['average_order_value'])} per order across {f.num(t['orders'])} orders "
                f"(after discounts, before shipping and tax)"
                f"{_vs(_chg(t['average_order_value'], prev['average_order_value']), 'on the period before')}."
            )
            details = [money_row("Average order", "average_order_value")]
        else:
            ans = "No orders in this period."
    elif qid == "best_sales_day":
        days = [d for d in per["daily"] if d["orders"]]
        if days:
            best = max(days, key=lambda d: d["net_sales"])
            ans = f"{best['date']}: {f.money(best['net_sales'])} net sales from {f.num(best['orders'])} orders."
            details = [
                {
                    "label": d["date"],
                    "value": f.money(d["net_sales"]),
                    "sub": f"{f.num(d['orders'])} orders",
                }
                for d in sorted(days, key=lambda d: -d["net_sales"])[:5]
            ]
            prio = "good"
        else:
            ans = "No orders in this period."
    elif qid == "net_revenue":
        ans = (
            f"{f.money(t['net_sales'])} net sales: {f.money(t['gross_sales'])} gross, minus "
            f"{f.money(t['discounts'])} discounts and {f.money(t['refunds'])} refunds "
            "(shipping and tax not included)."
        )
        details = [
            money_row("Gross sales", "gross_sales"),
            money_row("Discounts", "discounts"),
            money_row("Refunds", "refunds"),
            money_row("Net sales", "net_sales"),
        ]
        if t["gross_sales"] and t["refunds"] / t["gross_sales"] > 0.1:
            prio = "warning"
            ans += f" Refunds are {f.pct(t['refunds'] / t['gross_sales'])} of gross sales."
    elif qid == "best_sellers":
        top = per["top_products"][:8]
        if top:
            ans = f"“{top[0]['product']}” sold most: {f.money(top[0]['net_sales'])} from {top[0]['units']} units."
            details = [
                {
                    "label": p["product"],
                    "value": f.money(p["net_sales"]),
                    "sub": f"{p['units']} units",
                }
                for p in top
            ]
            prio = "good"
        else:
            ans = "No products sold in this period."
    elif qid == "cac":
        if bl.get("cost_per_new_customer") is not None:
            ans = (
                f"{f.money(bl['cost_per_new_customer'])} of ad spend per new customer "
                f"({f.num(t['new_customers'])} new customers, {f.money(bl['ad_spend'])} spend). "
                "All new customers are counted, whatever brought them."
            )
            details = [
                {"label": "New customers", "value": f.num(t["new_customers"])},
                {"label": "Ad spend", "value": f.money(bl["ad_spend"])},
            ]
        elif not t["new_customers"]:
            ans = "No new customers in this period."
        else:
            ans = "Needs ad spend in the store's currency for this period."
    elif qid in ("profit", "margin"):
        if bl.get("estimated_profit") is not None:
            pr = per.get("profit") or {}
            lines = {x["key"]: x["amount"] for x in pr.get("lines") or []}
            cost = -lines["product_cost"] if "product_cost" in lines else t["product_cost"] or 0
            # The owner's own costs as one total: the separate amounts stay in the app.
            other = -sum(v for k, v in lines.items() if k in OWNER_COSTS)
            ans = (
                f"About {f.money(bl['estimated_profit'])} estimated profit "
                f"({f.pct(bl.get('estimated_margin'))} of net sales): {f.money(t['net_sales'])} net "
                f"sales minus {f.money(cost)} product cost and "
                f"{f.money(bl['ad_spend'] or 0)} ad spend"
            )
            if any(k in lines for k in OWNER_COSTS):
                ans += f", {'minus' if other >= 0 else 'plus'} {f.money(abs(other))} for the costs you entered"
            ans += f". This is {pr.get('basis') or 'after product cost and ad spend; other costs not included'}."
            details = [
                money_row("Net sales", "net_sales"),
                {"label": "Product cost", "value": f.money(cost)},
                {"label": "Ad spend", "value": f.money(bl["ad_spend"] or 0)},
                *(
                    {"label": label, "value": f.money(abs(lines[k]))}
                    for k, label in OWNER_COSTS.items()
                    if k in lines
                ),
                {"label": "Estimated profit", "value": f.money(bl["estimated_profit"])},
            ]
            prio = "good" if bl["estimated_profit"] > 0 else "critical"
        else:
            cov = t.get("cost_coverage")
            ans = (
                f"Only {f.pct(cov or 0)} of product sales have a cost per item in Shopify, so "
                "profit is not estimated."
            )
    elif qid == "profitable_products":
        top = [p for p in per["profitable_products"] if p["gross_profit"] is not None][:8]
        if top:
            ans = (
                f"“{top[0]['product']}” made the most gross profit: {f.money(top[0]['gross_profit'])} "
                f"({f.pct(top[0]['margin'])} margin, before ad spend)."
            )
            details = [
                {
                    "label": p["product"],
                    "value": f.money(p["gross_profit"]),
                    "sub": f"{f.pct(p['margin'])} margin · {p['units']} units",
                }
                for p in top
            ]
            prio = "good"
    elif qid == "profit_vs_last_month":
        pb = per.get("previous_blended") or {}
        now_p, before_p = bl.get("estimated_profit"), pb.get("estimated_profit")
        if now_p is not None and before_p is not None:
            ch = _chg(now_p, before_p)
            ans = (
                f"Estimated profit {f.money(now_p)} against {f.money(before_p)} in the period "
                f"before ({f.change(ch)})."
            )
            prio = "good" if now_p >= before_p else "warning"
    elif qid == "returning_customers":
        if t["customers"]:
            ans = (
                f"{f.num(t['returning_customers'])} of {f.num(t['customers'])} customers had bought before; "
                f"{f.pct(t['returning_order_share'])} of orders came from returning customers. "
                "Based on the order history getmatics has imported."
            )
            details = [
                {"label": "New customers", "value": f.num(t["new_customers"])},
                {"label": "Returning customers", "value": f.num(t["returning_customers"])},
            ]
        else:
            ans = "No orders with a customer in this period."
    return {"answer": ans, "details": details, "priority": prio}


# Questions only Google Ads data can answer (Meta Ads has no keywords).
GOOGLE_ONLY = {"converting_keywords", "google_vs_meta"}


def _has(ctx: _Ctx, source: str, qid: str) -> bool:
    """Is the source connected? Advertising questions written for Google Ads are
    answered from Meta Ads too, unless they need Google-only data."""
    if source in ctx.connected:
        return True
    return source == "google_ads" and "meta_ads" in ctx.connected and qid not in GOOGLE_ONLY


def _hint(inp: dict[str, Any], source: str) -> str:
    if source in (web_insights.GA, web_insights.GSC) and inp.get("website_open"):
        return SOURCES[source]["hint"].replace(" (coming soon)", " in Integrations")
    return SOURCES[source]["hint"]


def _web_answer(q: Q, inp: dict[str, Any]) -> dict[str, Any]:
    store, ga = inp.get("store") or {}, (inp.get("website") or {}).get("ga") or {}
    return web_insights.answer(q["id"], inp, _Fmt(store.get("currency")), _Fmt(ga.get("currency")))


def _web_questions(inp: dict[str, Any]) -> list[dict[str, Any]]:
    """The answered website questions alone, for a period without ad activity."""
    connected = set(inp.get("connected") or [])
    out = []
    for q in QUESTIONS:
        if q["id"] in web_insights.ANSWERED and set(q["requires"]) <= connected:
            a = _web_answer(q, inp)
            if a["answer"]:
                out.append(
                    {**q, "status": "answered", **a, "missing": [], "hint": None, "note": None}
                )
    return sorted(out, key=lambda q: _rank(q["priority"]))


def _questions(ctx: _Ctx, camps, alerts, recs) -> list[dict[str, Any]]:
    out = []
    for q in QUESTIONS:
        missing = [s for s in q["requires"] if not _has(ctx, s, q["id"])]
        if missing:
            out.append(
                {
                    **q,
                    "status": "unavailable",
                    "priority": "none",
                    "answer": None,
                    "details": [],
                    "missing": missing,
                    "hint": _hint(ctx.inp, missing[0]),
                    "note": "Needs " + " and ".join(SOURCES[s]["name"] for s in missing) + ".",
                }
            )
            continue
        # Shopify makes these complete only where the answer includes store figures.
        partial = [
            s
            for s in q["complete_with"]
            if not _has(ctx, s, q["id"]) or (s == "shopify" and q["id"] not in STORE_COMPLETES)
        ]
        if q["id"] in STORE_ANSWERED:
            a = _store_answer(q, ctx)
        elif q["id"] in web_insights.ANSWERED:
            a = _web_answer(q, ctx.inp)
        else:
            a = _answer(q, ctx, camps, alerts, recs)
            store = ctx.inp.get("store")
            if a["answer"] and store and q["id"] in STORE_COMPLETES:
                key = {
                    "weekly_report": "last_7_days",
                    "month_changes": "month_to_date",
                }.get(q["id"])
                if key:
                    a["answer"] += " " + _store_line(_Fmt(store["currency"]), store[key])
                else:
                    per = store["period"]
                    a["answer"] += " " + _store_line(
                        _Fmt(store["currency"]),
                        {
                            "totals": per["totals"],
                            "previous": per["previous"],
                            "previous_start": ctx.inp["previous_period"]["start"],
                            "previous_end": ctx.inp["previous_period"]["end"],
                        },
                    )
        if not a["answer"]:
            # The source is connected but getmatics can't read it yet: say so rather
            # than show an empty (or zero) answer.
            out.append(
                {
                    **q,
                    "status": "unavailable",
                    "priority": "none",
                    "answer": None,
                    "details": [],
                    "missing": [],
                    "hint": None,
                    "note": "getmatics can't answer this from the connected data yet.",
                }
            )
            continue
        out.append(
            {
                **q,
                "status": "partial" if partial else "answered",
                **a,
                "missing": partial,
                "hint": SOURCES[partial[0]]["hint"] if partial else None,
                "note": (
                    (f"From {ctx.ads} data only. " if "google_ads" in q["requires"] else "")
                    + " and ".join(SOURCES[s]["name"] for s in partial)
                    + " would make this complete."
                    if partial
                    else None
                ),
            }
        )
    status_order = {"answered": 0, "partial": 0, "unavailable": 1}
    # Most urgent first; questions that can't be answered yet go last.
    out.sort(key=lambda q: (status_order[q["status"]], _rank(q["priority"])))
    return out


def build(inp: dict[str, Any]) -> dict[str, Any]:
    from getmatics.metrics import summary

    result = _build(inp)
    result["summaries"] = summary.build(inp, result, _Fmt)
    return result


def _build(inp: dict[str, Any]) -> dict[str, Any]:
    connected = inp.get("connected") or []
    sources = [
        {"id": k, "name": v["name"], "connected": k in connected, "hint": _hint(inp, k)}
        for k, v in SOURCES.items()
    ]
    base = {
        "currency": inp.get("currency"),
        "period": inp.get("period"),
        "previous_period": inp.get("previous_period"),
        "sources": sources,
        "rules": RULE_TEXT,
        "targets": inp.get("targets"),
    }
    if inp.get("totals") is None:
        status = "mixed_currency" if inp.get("mixed_currency") else "no_data"
        last = inp.get("last_activity")
        suggestion = None
        if status == "no_data" and last:
            end = date.fromisoformat(last)
            suggestion = {"start": (end - timedelta(days=29)).isoformat(), "end": last}
        return {
            **base,
            "status": status,
            "last_activity": last,
            "suggested_period": suggestion,
            "headline": None,
            "sample": None,
            "alerts": [],
            "metric_flags": {},
            "campaigns": {"top": [], "wasting": [], "history": [], "count": 0},
            "recommendations": [],
            "questions": _web_questions(inp),
        }
    ctx = _Ctx(inp)
    f = ctx.fmt
    camps = _classify(ctx)
    alerts = _alerts(ctx, camps)
    recs = _recommendations(ctx, camps)
    top = [c for c in camps if c["verdict"] == "top"]
    top.sort(key=lambda c: -(c["conversions_value"] if ctx.use_value else c["conversions"]))
    wasting = sorted(
        [c for c in camps if c["verdict"] == "wasting"],
        key=lambda c: (not c["active"], -c["wasted"]),
    )
    history = [
        {k: c[k] for k in ("campaign", "campaign_id", "account", "status", "cost", "conversions")}
        for c in camps
        if not c["active"]
    ]
    unconverted = sum(c["cost"] for c in wasting if c["issue"] == "no_conversions")
    excess = sum(c["wasted"] for c in wasting if c["issue"] != "no_conversions")

    summary = f"You spent {f.money(ctx.cost)}"
    if ctx.conv:
        summary += f" for {f.num(ctx.conv)} conversions" + (
            f" worth {f.money(ctx.value)} (ROAS {f.x(ctx.roas)})."
            if ctx.use_value
            else f" ({f.money(ctx.cpa)} each)."
        )
    else:
        summary += f" and {ctx.reporter} reports no conversions."
    if unconverted > 0:
        summary += (
            f" {f.money(unconverted)} ({f.pct(unconverted / ctx.cost)}) went to campaigns "
            "with no conversions."
        )
    if excess > 0:
        summary += (
            f" Campaigns below {'your target' if ctx.has_target else 'the account average'} "
            f"used about {f.money(excess)} more than needed for their result (estimate)."
        )
    if ctx.conv and not unconverted and not excess:
        summary += " No campaign crossed the configured thresholds."
    if ctx.conv and not ctx.enough:
        summary += (
            f" Only {f.num(ctx.conv)} conversion{_s(ctx.conv)} in this period: too little "
            "data for firm conclusions."
        )
    sample_note = (
        f"{f.num(ctx.conv)} conversions: enough for firm conclusions."
        if ctx.enough
        else f"Only {f.num(ctx.conv)} conversion{_s(ctx.conv)} (minimum {ctx.min_conv}): "
        "too little data for firm conclusions. Try a longer period."
    )

    return {
        **base,
        "status": "ok",
        "judged_against": ctx.basis,
        "target_used": ctx.target_used,
        "sample": {
            "conversions": ctx.conv,
            "minimum": ctx.min_conv,
            "enough": ctx.enough,
            "note": sample_note,
            "lag_days": ctx.lag_days,
        },
        "headline": {
            "cost": ctx.cost,
            "conversions": ctx.conv,
            "conversions_value": ctx.value,
            "roas": ctx.roas,
            "cost_per_conversion": ctx.cpa,
            "value_tracking": ctx.use_value,
            "changes": {
                k: _pct(ctx.t, k)
                for k in ("cost", "conversions", "conversions_value", "roas", "cost_per_conversion")
            },
            "spend_without_conversions": round(unconverted, 2),
            "spend_without_conversions_share": _div(unconverted, ctx.cost),
            "estimated_excess": round(excess, 2),
            "threshold_note": None
            if unconverted or excess
            else "No campaign crossed the configured thresholds. That is not proof that "
            "no spend is wasted.",
            "summary": summary,
        },
        "alerts": alerts,
        "metric_flags": _metric_flags(alerts),
        "campaigns": {
            "top": top[:6],
            "wasting": wasting,
            "history": history,
            "count": len(camps),
        },
        "recommendations": recs,
        "questions": _questions(ctx, camps, alerts, recs),
    }


if __name__ == "__main__":  # demo server: figures on stdin -> insights on stdout
    print(json.dumps(build(json.load(sys.stdin))))
