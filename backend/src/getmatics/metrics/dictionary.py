"""Metric dictionary. Ratios are always computed from summed raw counts, never
averaged, so they match Google Ads for any period or grouping."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

Unit = Literal["count", "money", "ratio", "multiple", "number"]


@dataclass(frozen=True)
class Metric:
    name: str
    label: str
    unit: Unit
    definition: str


METRICS: dict[str, Metric] = {
    m.name: m
    for m in [
        Metric("impressions", "Impressions", "count", "Times an ad was shown."),
        Metric("clicks", "Clicks", "count", "Clicks on ads."),
        Metric("cost", "Spend", "money", "Cost in the account currency (cost_micros / 1,000,000)."),
        Metric(
            "conversions",
            "Conversions",
            "number",
            "Google-reported conversions from conversion actions included in 'Conversions'.",
        ),
        Metric(
            "conversions_value",
            "Conversion value",
            "money",
            "Google-reported value of those conversions (platform-reported, not verified sales "
            "or revenue).",
        ),
        Metric("all_conversions", "All conversions", "number", "All conversion actions."),
        Metric(
            "all_conversions_value", "All conversion value", "money", "Value of all conversions."
        ),
        Metric("ctr", "CTR", "ratio", "clicks / impressions"),
        Metric("avg_cpc", "Avg. CPC", "money", "cost / clicks"),
        Metric("cpm", "CPM", "money", "cost / impressions x 1,000"),
        Metric("conversion_rate", "Conversion rate", "ratio", "conversions / clicks"),
        Metric(
            "cost_per_conversion",
            "Cost per conversion",
            "money",
            "cost / conversions. Not customer acquisition cost (CAC).",
        ),
        Metric(
            "roas",
            "ROAS (platform-reported)",
            "multiple",
            "conversions_value / cost. Not profit or margin.",
        ),
        Metric(
            "value_per_conversion",
            "Value per conversion",
            "money",
            "conversions_value / conversions. Not average order value (AOV).",
        ),
        Metric(
            "search_impression_share",
            "Search impression share",
            "ratio",
            "impressions / eligible impressions, Search campaigns only. Google reports values "
            "below 10% as 0.0999 and above 90% as 0.9001.",
        ),
        Metric(
            "search_budget_lost_impression_share",
            "Search IS lost (budget)",
            "ratio",
            "Share of eligible impressions lost to budget.",
        ),
        Metric(
            "search_rank_lost_impression_share",
            "Search IS lost (rank)",
            "ratio",
            "Share of eligible impressions lost to ad rank.",
        ),
    ]
}

BASE = [
    "impressions",
    "clicks",
    "cost_micros",
    "conversions",
    "conversions_value",
    "all_conversions",
    "all_conversions_value",
]
SORTABLE = [
    "impressions",
    "clicks",
    "cost",
    "conversions",
    "conversions_value",
    "ctr",
    "avg_cpc",
    "cpm",
    "conversion_rate",
    "cost_per_conversion",
    "roas",
]

_MICROS = Decimal(1_000_000)
_PLACES = {"count": None, "money": "0.01", "ratio": "0.0001", "multiple": "0.01", "number": "0.01"}


def _q(value: Decimal | None, unit: Unit) -> Decimal | int | None:
    if value is None:
        return None
    places = _PLACES[unit]
    if places is None:
        return int(value)
    return value.quantize(Decimal(places), ROUND_HALF_UP)


def _div(a: Decimal, b: Decimal) -> Decimal | None:
    return a / b if b else None


def derive(raw: dict[str, Any]) -> dict[str, Any]:
    """Raw sums (impressions, clicks, cost_micros, ...) -> every metric, rounded."""
    impr = Decimal(raw.get("impressions") or 0)
    clicks = Decimal(raw.get("clicks") or 0)
    cost = Decimal(raw.get("cost_micros") or 0) / _MICROS
    conv = Decimal(raw.get("conversions") or 0)
    value = Decimal(raw.get("conversions_value") or 0)
    out = {
        "impressions": impr,
        "clicks": clicks,
        "cost": cost,
        "conversions": conv,
        "conversions_value": value,
        "all_conversions": Decimal(raw.get("all_conversions") or 0),
        "all_conversions_value": Decimal(raw.get("all_conversions_value") or 0),
        "ctr": _div(clicks, impr),
        "avg_cpc": _div(cost, clicks),
        "cpm": _div(cost * 1000, impr),
        "conversion_rate": _div(conv, clicks),
        "cost_per_conversion": _div(cost, conv),
        "roas": _div(value, cost),
        "value_per_conversion": _div(value, conv),
    }
    # Impression share: weighted by eligible impressions (impressions / share).
    eligible = raw.get("eligible_impressions")
    if eligible:
        e = Decimal(eligible)
        out["search_impression_share"] = _div(Decimal(raw.get("is_impressions") or 0), e)
        out["search_budget_lost_impression_share"] = _div(Decimal(raw.get("budget_lost") or 0), e)
        out["search_rank_lost_impression_share"] = _div(Decimal(raw.get("rank_lost") or 0), e)
    return {k: _q(v, METRICS[k].unit) for k, v in out.items()}
