"""Meta Ads reports we sync, and how they land in the shared ad tables.

Meta's objects map onto the Google Ads shapes: campaigns -> campaigns, ad sets ->
ad groups, ads -> ads. Daily figures go in the same gads_*_daily tables and report
names (so coverage, data quality, insights, goals and AI tools treat both alike):

  spend              -> cost_micros (Meta reports money in the account currency)
  inline_link_clicks -> clicks (link clicks: comparable with Google's clicks)
  actions            -> conversions: the account's counted events (purchases and
                        leads unless the workspace picks others); all_conversions:
                        every event we track
  publisher_platform -> breakdown "platform" (Facebook, Instagram, ...)

Conversions use each ad account's own attribution setting in Meta.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import Table

from getmatics.metrics import geo
from getmatics.sync import tables as t

Kind = Literal["entity", "daily", "monthly"]


@dataclass(frozen=True)
class Event:
    key: str
    label: str
    category: str  # Google-style category, so goals suggest an outcome
    # Meta action types for this event, first found wins (the aggregated "omni" type
    # where Meta reports one, else the website pixel type). Never summed: they overlap.
    action_types: tuple[str, ...]


EVENTS: dict[str, Event] = {
    e.key: e
    for e in (
        Event(
            "purchase",
            "Purchases",
            "PURCHASE",
            ("omni_purchase", "purchase", "offsite_conversion.fb_pixel_purchase"),
        ),
        Event(
            "lead",
            "Leads",
            "LEAD",
            ("lead", "offsite_conversion.fb_pixel_lead", "onsite_conversion.lead_grouped"),
        ),
        Event(
            "messaging",
            "Messaging conversations started",
            "CONTACT",
            ("onsite_conversion.messaging_conversation_started_7d",),
        ),
        Event(
            "complete_registration",
            "Registrations completed",
            "SIGNUP",
            (
                "omni_complete_registration",
                "complete_registration",
                "offsite_conversion.fb_pixel_complete_registration",
            ),
        ),
        Event(
            "add_to_cart",
            "Adds to cart",
            "ADD_TO_CART",
            ("omni_add_to_cart", "add_to_cart", "offsite_conversion.fb_pixel_add_to_cart"),
        ),
        Event(
            "initiate_checkout",
            "Checkouts initiated",
            "BEGIN_CHECKOUT",
            (
                "omni_initiated_checkout",
                "initiate_checkout",
                "offsite_conversion.fb_pixel_initiate_checkout",
            ),
        ),
        Event(
            "add_payment_info",
            "Payment info added",
            "ADD_PAYMENT_INFO",
            ("add_payment_info", "offsite_conversion.fb_pixel_add_payment_info"),
        ),
        Event("subscribe", "Subscriptions", "SUBSCRIBE_PAID", ("subscribe_total", "subscribe")),
        Event("start_trial", "Trials started", "SIGNUP", ("start_trial_total", "start_trial")),
        Event("contact", "Contacts", "CONTACT", ("contact_total", "contact")),
        Event(
            "schedule", "Appointments scheduled", "BOOK_APPOINTMENT", ("schedule_total", "schedule")
        ),
        Event(
            "submit_application",
            "Applications submitted",
            "SUBMIT_LEAD_FORM",
            ("submit_application_total", "submit_application"),
        ),
    )
}
DEFAULT_CONVERSION_EVENTS: tuple[str, ...] = ("purchase", "lead")


def event_id(key: str) -> int:
    """Stable numeric id for an event (conversion_action_id is a number)."""
    return int.from_bytes(hashlib.sha256(f"meta:{key}".encode()).digest()[:7], "big")


EVENT_BY_ID = {event_id(k): k for k in EVENTS}


def counted_events(configured: Iterable[str] | None) -> tuple[str, ...]:
    keys = tuple(k for k in (configured or ()) if k in EVENTS)
    return keys or DEFAULT_CONVERSION_EVENTS


# --- row helpers ------------------------------------------------------------------


def _int(v: Any) -> int | None:
    try:
        return None if v is None or v == "" else int(str(v))
    except ValueError:
        return None


def _dec(v: Any) -> Decimal:
    try:
        return Decimal(str(v)) if v not in (None, "") else Decimal(0)
    except ArithmeticError:
        return Decimal(0)


def _actions(row: dict[str, Any], key: str) -> dict[str, Decimal]:
    out: dict[str, Decimal] = {}
    for item in row.get(key) or []:
        if isinstance(item, dict) and item.get("action_type"):
            out[str(item["action_type"])] = _dec(item.get("value"))
    return out


def event_values(row: dict[str, Any]) -> dict[str, tuple[Decimal, Decimal]]:
    """Event key -> (count, value) for the events present in an insights row."""
    counts, values = _actions(row, "actions"), _actions(row, "action_values")
    out: dict[str, tuple[Decimal, Decimal]] = {}
    for event in EVENTS.values():
        found = next((a for a in event.action_types if a in counts or a in values), None)
        if found is not None:
            out[event.key] = (counts.get(found, Decimal(0)), values.get(found, Decimal(0)))
    return out


def metrics(row: dict[str, Any], counted: tuple[str, ...]) -> dict[str, Any]:
    ev = event_values(row)
    return {
        "impressions": _int(row.get("impressions")) or 0,
        "clicks": _int(row.get("inline_link_clicks")) or 0,
        "cost_micros": int((_dec(row.get("spend")) * 1_000_000).to_integral_value()),
        "conversions": sum((ev[k][0] for k in counted if k in ev), Decimal(0)),
        "conversions_value": sum((ev[k][1] for k in counted if k in ev), Decimal(0)),
        "all_conversions": sum((c for c, _ in ev.values()), Decimal(0)),
        "all_conversions_value": sum((v for _, v in ev.values()), Decimal(0)),
    }


def _day(row: dict[str, Any]) -> date:
    return date.fromisoformat(str(row["date_start"]))


# Meta's configured status -> the words the shared tables use (ENABLED, PAUSED, REMOVED).
_STATUS = {"ACTIVE": "ENABLED", "PAUSED": "PAUSED", "DELETED": "REMOVED", "ARCHIVED": "REMOVED"}

# Currencies Meta counts budgets in whole units (no cents); the rest use 1/100.
_WHOLE_UNIT_CURRENCIES = frozenset(
    {"CLP", "COP", "CRC", "HUF", "ISK", "IDR", "JPY", "KRW", "PYG", "TWD", "VND"}
)


def budget_micros(minor_units: Any, currency: str | None) -> int | None:
    value = _int(minor_units)
    if not value:
        return None
    per_unit = 1 if (currency or "").upper() in _WHOLE_UNIT_CURRENCIES else 100
    return value * 1_000_000 // per_unit


# --- reports ----------------------------------------------------------------------

Mapper = Callable[[dict[str, Any], "Context"], list[dict[str, Any]]]


@dataclass(frozen=True)
class Context:
    """What a mapper needs to know about the account."""

    counted: tuple[str, ...]
    currency: str | None


@dataclass(frozen=True)
class MetaReport:
    name: str
    title: str
    kind: Kind
    table: Table
    map_rows: Mapper
    # entity: the edge under act_<id> and its fields; None: built without an API call.
    edge: str | None = None
    params: dict[str, Any] = field(default_factory=dict)
    # daily: insights level and breakdowns.
    level: str | None = None
    fields: str = ""
    breakdowns: str | None = None
    scope: dict[str, Any] = field(default_factory=dict)
    channels: frozenset[str] | None = None

    def applies_to(self, account_channels: set[str]) -> bool:
        return True

    def insight_params(self) -> dict[str, Any]:
        params: dict[str, Any] = {"level": self.level, "fields": self.fields}
        if self.breakdowns:
            params["breakdowns"] = self.breakdowns
        return params


_METRIC_FIELDS = "spend,impressions,inline_link_clicks,actions,action_values"


def _one(fn: Callable[[dict[str, Any], Context], dict[str, Any] | None]) -> Mapper:
    def mapper(row: dict[str, Any], ctx: Context) -> list[dict[str, Any]]:
        out = fn(row, ctx)
        return [out] if out else []

    return mapper


CAMPAIGNS = MetaReport(
    name="campaigns",
    title="Campaigns",
    kind="entity",
    table=t.campaigns,
    edge="campaigns",
    params={"fields": "id,name,status,objective,daily_budget,lifetime_budget,bid_strategy"},
    map_rows=_one(
        lambda r, ctx: {
            "campaign_id": _int(r.get("id")),
            "name": r.get("name"),
            "status": _STATUS.get(str(r.get("status")), "ENABLED"),
            "channel_type": "META",
            "channel_sub_type": r.get("objective"),
            "bidding_strategy_type": r.get("bid_strategy"),
            "budget_amount_micros": budget_micros(r.get("daily_budget"), ctx.currency),
        }
    ),
)

AD_SETS = MetaReport(
    name="ad_groups",
    title="Ad sets",
    kind="entity",
    table=t.ad_groups,
    edge="adsets",
    params={"fields": "id,name,status,campaign_id,optimization_goal"},
    map_rows=_one(
        lambda r, ctx: {
            "ad_group_id": _int(r.get("id")),
            "campaign_id": _int(r.get("campaign_id")),
            "name": r.get("name"),
            "status": _STATUS.get(str(r.get("status")), "ENABLED"),
            "type": r.get("optimization_goal"),
        }
    ),
)


def _creative(r: dict[str, Any], key: str) -> list[str] | None:
    creative = r.get("creative") if isinstance(r.get("creative"), dict) else {}
    value = creative.get(key)
    return [value] if isinstance(value, str) and value else None


ADS = MetaReport(
    name="ads",
    title="Ads",
    kind="entity",
    table=t.ads,
    edge="ads",
    params={"fields": "id,name,status,adset_id,campaign_id,creative{title,body,link_url}"},
    map_rows=_one(
        lambda r, ctx: {
            "ad_group_id": _int(r.get("adset_id")),
            "ad_id": _int(r.get("id")),
            "campaign_id": _int(r.get("campaign_id")),
            "name": r.get("name"),
            "type": "META_AD",
            "status": _STATUS.get(str(r.get("status")), "ENABLED"),
            "final_urls": _creative(r, "link_url"),
            "headlines": _creative(r, "title"),
            "descriptions": _creative(r, "body"),
        }
    ),
)

# The events we track, as conversion actions (no API call: the list is ours). The
# counted ones are "included in Conversions", like Google's primary actions.
CONVERSION_ACTIONS = MetaReport(
    name="conversion_actions",
    title="Conversion events",
    kind="entity",
    table=t.conversion_actions,
    map_rows=lambda r, ctx: [
        {
            "conversion_action_id": event_id(e.key),
            "name": e.label,
            "category": e.category,
            "type": "META_EVENT",
            "status": "ENABLED",
            "primary_for_goal": e.key in ctx.counted,
            "include_in_conversions_metric": e.key in ctx.counted,
            "counting_type": None,
            "attribution_model": "META_ACCOUNT_SETTING",
            "click_through_lookback_window_days": None,
            "view_through_lookback_window_days": None,
        }
        for e in EVENTS.values()
    ],
)

CAMPAIGN_DAILY = MetaReport(
    name="campaign_daily",
    title="Campaign performance",
    kind="daily",
    table=t.campaign_daily,
    level="campaign",
    fields=f"campaign_id,{_METRIC_FIELDS}",
    map_rows=_one(
        lambda r, ctx: {
            "date": _day(r),
            "campaign_id": _int(r.get("campaign_id")),
            **metrics(r, ctx.counted),
        }
    ),
)


def _event_rows(r: dict[str, Any], ctx: Context) -> list[dict[str, Any]]:
    return [
        {
            "date": _day(r),
            "campaign_id": _int(r.get("campaign_id")),
            "conversion_action_id": event_id(key),
            "conversions": count if key in ctx.counted else Decimal(0),
            "conversions_value": value if key in ctx.counted else Decimal(0),
            "all_conversions": count,
            "all_conversions_value": value,
        }
        for key, (count, value) in event_values(r).items()
        if count or value
    ]


CONVERSION_ACTION_DAILY = MetaReport(
    name="conversion_action_daily",
    title="Conversions by event",
    kind="daily",
    table=t.conversion_action_daily,
    level="campaign",
    fields="campaign_id,actions,action_values",
    map_rows=_event_rows,
)

AD_SET_DAILY = MetaReport(
    name="ad_group_daily",
    title="Ad set performance",
    kind="daily",
    table=t.ad_group_daily,
    level="adset",
    fields=f"campaign_id,adset_id,{_METRIC_FIELDS}",
    map_rows=_one(
        lambda r, ctx: {
            "date": _day(r),
            "ad_group_id": _int(r.get("adset_id")),
            "campaign_id": _int(r.get("campaign_id")),
            **metrics(r, ctx.counted),
        }
    ),
)

AD_DAILY = MetaReport(
    name="ad_daily",
    title="Ad performance",
    kind="daily",
    table=t.ad_daily,
    level="ad",
    fields=f"campaign_id,adset_id,ad_id,{_METRIC_FIELDS}",
    map_rows=_one(
        lambda r, ctx: {
            "date": _day(r),
            "ad_group_id": _int(r.get("adset_id")),
            "ad_id": _int(r.get("ad_id")),
            "campaign_id": _int(r.get("campaign_id")),
            **metrics(r, ctx.counted),
        }
    ),
)

_DEVICES = {"mobile_app": "MOBILE", "mobile_web": "MOBILE", "desktop": "DESKTOP"}
PLATFORM_NAMES = {
    "facebook": "Facebook",
    "instagram": "Instagram",
    "audience_network": "Audience Network",
    "messenger": "Messenger",
    "threads": "Threads",
}


def _segment(segment_type: str, breakdown: str, value: Callable[[Any], str | None]) -> Mapper:
    def mapper(r: dict[str, Any], ctx: Context) -> list[dict[str, Any]]:
        seg = value(r.get(breakdown))
        if seg is None:
            return []
        return [
            {
                "date": _day(r),
                "campaign_id": _int(r.get("campaign_id")),
                "segment_type": segment_type,
                "segment_value": seg,
                **metrics(r, ctx.counted),
            }
        ]

    return mapper


def _device(v: Any) -> str | None:
    return _DEVICES.get(str(v), "OTHER") if v else None


def _platform(v: Any) -> str | None:
    return str(v).lower() if v else None


DEVICE_DAILY = MetaReport(
    name="device_daily",
    title="Device breakdown",
    kind="daily",
    table=t.campaign_segment_daily,
    scope={"segment_type": "device"},
    level="campaign",
    fields=f"campaign_id,{_METRIC_FIELDS}",
    breakdowns="device_platform",
    map_rows=_segment("device", "device_platform", _device),
)

COUNTRY_DAILY = MetaReport(
    name="country_daily",
    title="Country breakdown",
    kind="daily",
    table=t.campaign_segment_daily,
    scope={"segment_type": "country"},
    level="campaign",
    fields=f"campaign_id,{_METRIC_FIELDS}",
    breakdowns="country",
    map_rows=_segment("country", "country", lambda v: geo.criterion_from_alpha2(v) or None),
)

PLATFORM_DAILY = MetaReport(
    name="platform_daily",
    title="Facebook and Instagram breakdown",
    kind="daily",
    table=t.campaign_segment_daily,
    scope={"segment_type": "platform"},
    level="campaign",
    fields=f"campaign_id,{_METRIC_FIELDS}",
    breakdowns="publisher_platform",
    map_rows=_segment("platform", "publisher_platform", _platform),
)

ENTITY_REPORTS = [CAMPAIGNS, AD_SETS, ADS, CONVERSION_ACTIONS]
DAILY_REPORTS = [
    CAMPAIGN_DAILY,
    CONVERSION_ACTION_DAILY,
    AD_SET_DAILY,
    AD_DAILY,
    DEVICE_DAILY,
    COUNTRY_DAILY,
    PLATFORM_DAILY,
]
MONTHLY_REPORTS: list[MetaReport] = []
REPORTS: dict[str, MetaReport] = {r.name: r for r in [*ENTITY_REPORTS, *DAILY_REPORTS]}
