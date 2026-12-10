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
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.integrations.models import Integration, IntegrationStatus
from getmatics.metrics import service

# --- thresholds (shown to people under "How insights are worked out") ------------

RULES = {
    "zero_conversion_min_share": 0.05,  # a campaign needs >= 5% of spend to be flagged ...
    "zero_conversion_cpa_multiple": 2.0,  # ... and >= 2x the account's cost per conversion
    "low_efficiency_min_share": 0.10,  # low ROAS / high CPA flags need >= 10% of spend
    "low_roas_ratio": 0.5,  # ROAS under half the account's ROAS
    "high_cpa_ratio": 2.0,  # cost per conversion over 2x the account's
    "top_min_share": 0.05,
    "top_ratio": 1.2,  # ROAS >= 1.2x the account's (or CPA <= account / 1.2)
    "critical_waste_share": 0.15,  # waste >= 15% of all spend is critical
    "budget_lost_is": 0.15,  # Search IS lost to budget
    "rank_lost_is": 0.40,  # Search IS lost to ad rank
    "spend_up_pct": 15.0,
    "efficiency_down_pct": 15.0,
    "cpa_up_pct": 25.0,
    "conversions_down_pct": 25.0,
    "segment_min_share": 0.10,  # devices, days
    "country_min_share": 0.05,
    "hour_min_share": 0.02,
    "weak_segment_ratio": 0.6,  # segment efficiency under 60% of the account's
    "low_quality_score": 4,
    "low_quality_min_share": 0.02,
}

RULE_TEXT = [
    "A campaign is wasting budget when it took at least 5% of spend and at least twice the "
    "account's cost per conversion without converting, or took at least 10% of spend at "
    "under half the account's ROAS (or over twice its cost per conversion).",
    "Estimated waste is all spend of non-converting campaigns, plus for low-return "
    "campaigns the spend above what the account average needs for the same result.",
    "A campaign is above the account average when it took at least 5% of spend at 1.2x or better the "
    "account's ROAS (or cost per conversion).",
    "Waste of 15% or more of all spend is critical.",
    "Spend up 15% or more while ROAS fell (or cost per conversion rose) 15% or more versus "
    "the previous period is critical.",
    "Search terms, keywords and products are flagged when they spent at least one average "
    "conversion's cost without converting.",
    "Devices, countries, days and hours are flagged when they carry a meaningful share of "
    "spend at under 60% of the account's efficiency.",
    "All conversions and values are Google-reported: not verified sales, revenue, customers or profit.",
]

SEVERITY = ["critical", "warning", "opportunity", "info", "good", "none"]

# --- data sources (questions light up as these are connected) --------------------

SOURCES: dict[str, dict[str, str]] = {
    "google_ads": {"name": "Google Ads", "hint": "Connect Google Ads"},
    "shopify": {"name": "Shopify", "hint": "Connect Shopify (coming soon)"},
    "meta_ads": {"name": "Meta Ads", "hint": "Connect Meta Ads (coming soon)"},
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
        "hint": "Add product costs (comes with Shopify)",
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
    providers = (
        await session.scalars(
            select(Integration.provider).where(
                Integration.workspace_id == scope.workspace_id,
                Integration.status == IntegrationStatus.CONNECTED,
            )
        )
    ).all()
    out = {p for p in providers if p in SOURCES}
    if scope.accounts:
        out.add("google_ads")
    else:
        out.discard("google_ads")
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


async def gather(
    session: AsyncSession, scope: service.Scope, today: date | None = None
) -> dict[str, Any]:
    """Every figure build() needs, as plain JSON-able values."""
    yesterday = (today or date.today()) - timedelta(days=1)
    ps, pe = _prev(scope.start, scope.end)
    summary = await service.compare(session, scope, ps, pe)
    out: dict[str, Any] = {
        "currency": summary["currency"],
        "period": _plain(summary["period"]),
        "previous_period": _plain(summary["previous_period"]),
        "totals": _plain(summary["totals"]),
        "accounts": len(scope.accounts),
        "mixed_currency": summary["totals"] is None and len(summary["results"]) > 1,
        "last_activity": _plain(summary.get("last_activity")),
        "connected": await connected_sources(session, scope),
        "data_quality": _plain(summary["data_quality"]),
        "warnings": summary["warnings"],
    }
    if summary["totals"] is None:
        return out

    prev_scope = dataclasses.replace(scope, start=ps, end=pe)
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


async def insights(
    session: AsyncSession, scope: service.Scope, today: date | None = None
) -> dict[str, Any]:
    inputs = await gather(session, scope, today)
    result = build(inputs)
    return {
        "workspace": {"id": scope.workspace_id, "name": scope.workspace_name},
        "accounts": [
            {"id": a.customer_id, "name": a.name, "currency": a.currency} for a in scope.accounts
        ],
        "source": service.SOURCE,
        "data_quality": inputs["data_quality"],
        "warnings": inputs["warnings"],
        **result,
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
        self.roas = _div(self.value, self.cost)
        self.cpa = _div(self.cost, self.conv)
        self.use_value = self.value > 0
        self.tracking_missing = self.cost > 0 and self.conv == 0
        self.connected = set(inp.get("connected") or [])

    # efficiency helpers: higher is better for both modes
    def eff(self, cost: float, conv: float, value: float) -> float | None:
        if self.use_value:
            return _div(value, cost)
        cpa = _div(cost, conv)
        return None if cpa is None else 1 / cpa

    @property
    def overall_eff(self) -> float | None:
        return self.eff(self.cost, self.conv, self.value)

    def eff_label(self, cost: float, conv: float, value: float) -> str:
        if self.use_value:
            return f"ROAS {self.fmt.x(_div(value, cost))}"
        return f"cost per conversion {self.fmt.money(_div(cost, conv))}"

    @property
    def overall_label(self) -> str:
        return self.eff_label(self.cost, self.conv, self.value)


def _classify(ctx: _Ctx) -> list[dict[str, Any]]:
    out = []
    f = ctx.fmt
    prev = {(r["account"], r.get("campaign_id")): r for r in ctx.inp.get("campaigns_prev", [])}
    for r in ctx.inp.get("campaigns", []):
        cost, conv, value = (
            _f(r.get("cost")),
            _f(r.get("conversions")),
            _f(r.get("conversions_value")),
        )
        if cost <= 0:
            continue
        share = cost / ctx.cost if ctx.cost else 0
        verdict, reasons, wasted, severity = "ok", [], 0.0, "none"
        eff = ctx.eff(cost, conv, value)
        if ctx.tracking_missing:
            verdict = "unknown"
        elif conv == 0:
            floor = max(
                RULES["zero_conversion_min_share"] * ctx.cost,
                RULES["zero_conversion_cpa_multiple"] * (ctx.cpa or 0),
            )
            if cost >= floor:
                verdict, wasted = "wasting", cost
                reasons.append(
                    f"Spent {f.money(cost)} ({f.pct(share)} of spend) with no conversions."
                )
        elif share >= RULES["low_efficiency_min_share"]:
            if ctx.use_value and ctx.roas and (value / cost) < RULES["low_roas_ratio"] * ctx.roas:
                verdict = "wasting"
                wasted = max(0.0, cost - value / ctx.roas)
                reasons.append(
                    f"ROAS {f.x(value / cost)} against {f.x(ctx.roas)} for the account, "
                    f"on {f.pct(share)} of spend."
                )
            elif (
                not ctx.use_value and ctx.cpa and (cost / conv) > RULES["high_cpa_ratio"] * ctx.cpa
            ):
                verdict = "wasting"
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
            and ctx.overall_eff
            and eff >= RULES["top_ratio"] * ctx.overall_eff
        ):
            verdict, severity = "top", "good"
            reasons.append(
                f"{ctx.eff_label(cost, conv, value).capitalize()} against "
                f"{ctx.overall_label} for the account."
            )
        if verdict == "wasting":
            severity = (
                "critical" if wasted >= RULES["critical_waste_share"] * ctx.cost else "warning"
            )
        bl = r.get("search_budget_lost_impression_share")
        rl = r.get("search_rank_lost_impression_share")
        budget_limited = (
            bl is not None
            and bl >= RULES["budget_lost_is"]
            and verdict in ("top", "ok")
            and conv > 0
            and eff is not None
            and ctx.overall_eff is not None
            and eff >= ctx.overall_eff
        )
        p = prev.get((r["account"], r.get("campaign_id")), {})
        out.append(
            {
                "account": r["account"],
                "account_name": r.get("account_name"),
                "campaign_id": r.get("campaign_id"),
                "campaign": r.get("campaign") or str(r.get("campaign_id")),
                "channel": r.get("channel"),
                "status": r.get("status"),
                "daily_budget": r.get("daily_budget"),
                "cost": cost,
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
                "severity": severity,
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


def _alerts(ctx: _Ctx, campaigns: list[dict[str, Any]], wasted: float) -> list[dict[str, Any]]:
    f, t = ctx.fmt, ctx.t
    alerts: list[dict[str, Any]] = []

    def add(id_, severity, title, detail, metrics, action=None):
        alerts.append(
            {
                "id": id_,
                "severity": severity,
                "title": title,
                "detail": detail,
                "metrics": metrics,
                "action": action,
            }
        )

    if ctx.tracking_missing:
        add(
            "no_conversions",
            "critical",
            "No conversions recorded",
            f"{f.money(ctx.cost)} spent and Google reports no conversions. Check that "
            "conversion tracking works before judging any campaign.",
            ["conversions", "cost_per_conversion"],
            "Check conversion tracking in Google Ads (Goals > Conversions).",
        )
    cost_up = _pct(t, "cost")
    roas_ch = _pct(t, "roas") if ctx.use_value else None
    cpa_ch = _pct(t, "cost_per_conversion")
    eff_down = (roas_ch is not None and roas_ch <= -RULES["efficiency_down_pct"]) or (
        not ctx.use_value and cpa_ch is not None and cpa_ch >= RULES["efficiency_down_pct"]
    )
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
            ["cost", "roas" if ctx.use_value else "cost_per_conversion"],
            "See which campaigns grew spend on the Insights page.",
        )
    if wasted > 0 and ctx.cost:
        share = wasted / ctx.cost
        n = sum(1 for c in campaigns if c["verdict"] == "wasting")
        add(
            "wasted_spend",
            "critical" if share >= RULES["critical_waste_share"] else "warning",
            f"{f.money(wasted)} likely wasted",
            f"{f.pct(share)} of spend went to {n} campaign{'s' if n != 1 else ''} with "
            "no conversions or a return well below the account.",
            ["cost"],
            "Review the campaigns wasting budget.",
        )
    if ctx.use_value and ctx.roas is not None and ctx.roas < 1:
        add(
            "roas_below_one",
            "warning",
            "Ads cost more than they bring back",
            f"ROAS is {f.x(ctx.roas)}: each {f.money(1)} spent returned "
            f"{f.money(ctx.roas)} in Google-reported value.",
            ["roas"],
        )
    elif ctx.use_value and roas_ch is not None and roas_ch <= -RULES["efficiency_down_pct"]:
        if not any(a["id"] == "spend_up_return_down" for a in alerts):
            add(
                "roas_down",
                "warning",
                "ROAS dropped",
                f"ROAS {f.change(roas_ch)} versus the previous period, to {f.x(ctx.roas)}.",
                ["roas"],
            )
    if (
        cpa_ch is not None
        and cpa_ch >= RULES["cpa_up_pct"]
        and not any(a["id"] == "spend_up_return_down" for a in alerts)
    ):
        add(
            "cpa_up",
            "warning",
            "Conversions got more expensive",
            f"Cost per conversion {f.change(cpa_ch)} to {f.money(ctx.cpa)}.",
            ["cost_per_conversion"],
        )
    conv_ch = _pct(t, "conversions")
    if conv_ch is not None and conv_ch <= -RULES["conversions_down_pct"] and ctx.conv > 0:
        add(
            "conversions_down",
            "warning",
            "Conversions fell",
            f"Conversions {f.change(conv_ch)} versus the previous period.",
            ["conversions"],
        )
    limited = [c for c in campaigns if c["budget_limited"]]
    if limited:
        names = ", ".join(c["campaign"] for c in limited[:3])
        add(
            "budget_limited",
            "opportunity",
            "Good campaigns are capped by budget",
            f"{names} {'loses' if len(limited) == 1 else 'lose'} Search impressions to "
            "budget while returning at or above the account average.",
            ["conversions_value" if ctx.use_value else "conversions"],
            "Move budget from wasting campaigns to these.",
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


def _recommendations(ctx: _Ctx, campaigns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    f = ctx.fmt
    recs: list[dict[str, Any]] = []

    def add(id_, severity, title, why, action, saving=None, gain=False, items=None):
        recs.append(
            {
                "id": id_,
                "severity": severity,
                "title": title,
                "why": why,
                "action": action,
                "impact": (
                    {"kind": "grow" if gain else "save", "amount": round(saving, 2)}
                    if saving
                    else None
                ),
                "items": items or [],
            }
        )

    if ctx.tracking_missing:
        add(
            "check_tracking",
            "critical",
            "Check conversion tracking",
            f"{f.money(ctx.cost)} spent with no conversions recorded anywhere.",
            "In Google Ads, open Goals > Conversions and check each primary action shows "
            "recent conversions. Fix tracking before cutting campaigns.",
        )
        return recs

    for c in [c for c in campaigns if c["verdict"] == "wasting"][:6]:
        if c["conversions"] == 0:
            action = (
                "Check its search terms and landing page. If nothing converts within a "
                "week, pause it and move the budget to a campaign that converts."
            )
            title = f"Fix or pause “{c['campaign']}”"
        else:
            action = (
                "Lower its budget, or set a target ROAS / target CPA so Google bids less "
                "for clicks that don't convert. Check its weakest ad groups and products."
            )
            title = f"Rein in “{c['campaign']}”"
        add(
            f"campaign_{c['account']}_{c['campaign_id']}",
            c["severity"],
            title,
            " ".join(c["reasons"]),
            action,
            c["wasted"],
        )

    limited = [c for c in campaigns if c["budget_limited"]]
    if limited:
        add(
            "raise_budgets",
            "opportunity",
            "Give your best campaigns more budget",
            "These campaigns convert at or above the account average but lose Search "
            "impressions because the budget runs out.",
            "Raise their daily budgets, funded by the savings above.",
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
        if (c["search_rank_lost_impression_share"] or 0) >= RULES["rank_lost_is"]
        and c["share_of_spend"] >= RULES["top_min_share"]
    ]
    if rank_lost:
        add(
            "ad_rank",
            "info",
            "Improve ad rank on Search",
            "These campaigns lose many impressions to ad rank (bids and quality).",
            "Tighten keyword-to-ad relevance, improve landing pages and ad assets, then "
            "review bids.",
            items=[
                {
                    "label": c["campaign"],
                    "detail": f"{f.pct(c['search_rank_lost_impression_share'])} of impressions lost to rank",
                }
                for c in rank_lost[:5]
            ],
        )

    min_cost = ctx.cpa or 0
    terms = _zero_conv(ctx, ctx.inp.get("search_terms", []), max(min_cost, 0.005 * ctx.cost))
    if terms:
        total = sum(_f(r["cost"]) for r in terms)
        add(
            "negative_keywords",
            "warning" if total >= 0.03 * ctx.cost else "info",
            "Add negative keywords",
            f"{len(terms)} search term{'s' if len(terms) != 1 else ''} spent "
            f"{f.money(total)} without converting.",
            "Add the irrelevant ones as negative keywords (exact or phrase).",
            total,
            items=[
                {
                    "label": r.get("search_term"),
                    "detail": f"{f.money(_f(r['cost']))}, {f.num(_f(r.get('clicks')))} clicks, 0 conv.",
                }
                for r in sorted(terms, key=lambda r: -_f(r["cost"]))[:10]
            ],
        )
    kws = _zero_conv(ctx, ctx.inp.get("keywords", []), max(min_cost, 0.005 * ctx.cost))
    if kws:
        total = sum(_f(r["cost"]) for r in kws)
        add(
            "pause_keywords",
            "warning" if total >= 0.05 * ctx.cost else "info",
            "Pause or lower bids on keywords that don't convert",
            f"{len(kws)} keyword{'s' if len(kws) != 1 else ''} spent {f.money(total)} "
            "without converting.",
            "Pause them, or lower their bids and tighten the match type.",
            total,
            items=[
                {
                    "label": r.get("keyword"),
                    "detail": f"{(r.get('match_type') or '').title()} · {r.get('campaign') or ''} · {f.money(_f(r['cost']))}",
                }
                for r in sorted(kws, key=lambda r: -_f(r["cost"]))[:10]
            ],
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
            f"{len(low_qs)} keyword{'s' if len(low_qs) != 1 else ''} with Quality Score "
            f"{RULES['low_quality_score']} or less take a real share of spend; low scores "
            "raise what you pay per click.",
            "Write ads that repeat the keyword and send clicks to the most relevant page.",
            items=[
                {
                    "label": r.get("keyword"),
                    "detail": f"QS {r['quality_score']} · {f.money(_f(r['cost']))}",
                }
                for r in low_qs[:10]
            ],
        )
    prods = _zero_conv(ctx, ctx.inp.get("products", []), max(min_cost, 0.005 * ctx.cost))
    if prods:
        total = sum(_f(r["cost"]) for r in prods)
        add(
            "products",
            "warning" if total >= 0.05 * ctx.cost else "info",
            "Stop paying for products that don't sell",
            f"{len(prods)} product{'s' if len(prods) != 1 else ''} spent {f.money(total)} "
            "in Shopping / Performance Max without converting.",
            "Exclude them or move them to a low-budget listing group; check price and stock.",
            total,
            items=[
                {
                    "label": r.get("product_title") or r.get("product_item_id"),
                    "detail": f.money(_f(r["cost"])),
                }
                for r in sorted(prods, key=lambda r: -_f(r["cost"]))[:10]
            ],
        )
    for key, label, min_share, how in (
        (
            "devices",
            "device",
            RULES["segment_min_share"],
            "Lower bids for it (Search) or review the mobile landing page.",
        ),
        (
            "countries",
            "country",
            RULES["country_min_share"],
            "Lower bids or exclude it, unless it is a market you are building.",
        ),
        ("weekdays", "day", RULES["segment_min_share"], "Use an ad schedule to bid less on it."),
    ):
        weak = _weak_segments(ctx, _agg(ctx.inp.get(key, []), "segment"), min_share)
        if not weak:
            continue
        add(
            f"weak_{key}",
            "info",
            f"Spend less where it returns least ({label})",
            "Below 60% of the account's efficiency on a real share of spend.",
            how,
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
            "Add an ad schedule with lower bids for these hours (account time zone).",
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
            "Check these campaigns' budgets, bid strategy changes and new search terms.",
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
best_sellers | Sales and revenue | What are my best-selling products? | shopify |
gads_spend_last_month | Advertising performance | How much did I spend on Google Ads last month? | google_ads |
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
        return f"No Google Ads spend recorded {label} ({block['start']} to {block['end']}).", []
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
                f"{f.money(_cur(t, 'cost'))} on Google Ads from {b['start']} to {b['end']}"
                f"{_vs(_pct(t, 'cost'), 'on the month before')}."
            )
    elif qid == "ad_spend_total":
        ans = f"{f.money(ctx.cost)} on Google Ads in the selected period."
        if ctx.conv:
            ans += f" It brought {f.num(ctx.conv)} conversions" + (
                f" worth {f.money(ctx.value)} (ROAS {f.x(ctx.roas)})." if ctx.use_value else "."
            )
        details = [
            {"label": "Google Ads", "value": f.money(ctx.cost), "change": _pct(ctx.t, "cost")}
        ]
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
            total = sum(c["wasted"] for c in bad)
            ans = f"{len(bad)} campaign{'s' if len(bad) != 1 else ''}, about {f.money(total)} ({f.pct(total / ctx.cost)} of spend)."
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
            prio = worst([*bad, *[x for x in alerts if x["id"] == "wasted_spend"]])
        else:
            ans, prio = "None: no campaign crosses the waste thresholds in this period.", "good"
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
            "Best by efficiency among segments Google Ads reports: "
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
                    "value": f.money(r["impact"]["amount"]) if r["impact"] else "",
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


def _questions(ctx: _Ctx, camps, alerts, recs) -> list[dict[str, Any]]:
    out = []
    for q in QUESTIONS:
        missing = [s for s in q["requires"] if s not in ctx.connected]
        if missing:
            out.append(
                {
                    **q,
                    "status": "unavailable",
                    "priority": "none",
                    "answer": None,
                    "details": [],
                    "missing": missing,
                    "hint": SOURCES[missing[0]]["hint"],
                    "note": "Needs " + " and ".join(SOURCES[s]["name"] for s in missing) + ".",
                }
            )
            continue
        partial = [s for s in q["complete_with"] if s not in ctx.connected]
        a = _answer(q, ctx, camps, alerts, recs)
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
                    "From Google Ads data only. "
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
    connected = inp.get("connected") or []
    sources = [
        {"id": k, "name": v["name"], "connected": k in connected, "hint": v["hint"]}
        for k, v in SOURCES.items()
    ]
    base = {
        "currency": inp.get("currency"),
        "period": inp.get("period"),
        "previous_period": inp.get("previous_period"),
        "sources": sources,
        "rules": RULE_TEXT,
    }
    if inp.get("totals") is None:
        status = "mixed_currency" if inp.get("mixed_currency") else "no_data"
        return {
            **base,
            "status": status,
            "last_activity": inp.get("last_activity"),
            "headline": None,
            "alerts": [],
            "metric_flags": {},
            "campaigns": {"top": [], "wasting": [], "count": 0},
            "recommendations": [],
            "questions": [],
        }
    ctx = _Ctx(inp)
    f = ctx.fmt
    camps = _classify(ctx)
    wasted = sum(c["wasted"] for c in camps if c["verdict"] == "wasting")
    alerts = _alerts(ctx, camps, wasted)
    recs = _recommendations(ctx, camps)
    top = [c for c in camps if c["verdict"] == "top"]
    top.sort(key=lambda c: -(c["conversions_value"] if ctx.use_value else c["conversions"]))
    wasting = sorted([c for c in camps if c["verdict"] == "wasting"], key=lambda c: -c["wasted"])

    summary = f"You spent {f.money(ctx.cost)}"
    if ctx.conv:
        summary += f" for {f.num(ctx.conv)} conversions" + (
            f" worth {f.money(ctx.value)} (ROAS {f.x(ctx.roas)})."
            if ctx.use_value
            else f" ({f.money(ctx.cpa)} each)."
        )
    else:
        summary += " and Google reports no conversions."
    if wasted > 0:
        summary += f" About {f.money(wasted)} ({f.pct(wasted / ctx.cost)}) went to campaigns with no conversions or a weak return."
    elif ctx.conv:
        summary += " No campaign crosses the waste thresholds."

    return {
        **base,
        "status": "ok",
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
            "wasted": round(wasted, 2),
            "wasted_share": _div(wasted, ctx.cost),
            "summary": summary,
        },
        "alerts": alerts,
        "metric_flags": _metric_flags(alerts),
        "campaigns": {"top": top[:6], "wasting": wasting, "count": len(camps)},
        "recommendations": recs,
        "questions": _questions(ctx, camps, alerts, recs),
    }


if __name__ == "__main__":  # demo server: figures on stdin -> insights on stdout
    print(json.dumps(build(json.load(sys.stdin))))
