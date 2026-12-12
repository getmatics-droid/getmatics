"""Google Ads reports we sync: GAQL query, how each row maps to our columns, and
the table it lands in.

Rows come from the REST API as JSON in camelCase (``metrics.costMicros``). int64
values arrive as strings; we convert them. Field names were checked against the
Google Ads API v26 field reference.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import Table

from getmatics.sync import tables as t

Kind = Literal["entity", "daily", "monthly"]


def g(row: dict[str, Any], path: str) -> Any:
    value: Any = row
    for part in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def _int(v: Any) -> int | None:
    return None if v is None or v == "" else int(v)


def _dec(v: Any) -> Decimal | None:
    return None if v is None or v == "" else Decimal(str(v))


def _date(v: Any) -> date:
    return date.fromisoformat(str(v))


METRIC_FIELDS = """metrics.impressions, metrics.clicks, metrics.cost_micros,
  metrics.conversions, metrics.conversions_value,
  metrics.all_conversions, metrics.all_conversions_value"""


def _metrics(row: dict[str, Any]) -> dict[str, Any]:
    m = row.get("metrics") or {}
    return {
        "impressions": _int(m.get("impressions")) or 0,
        "clicks": _int(m.get("clicks")) or 0,
        "cost_micros": _int(m.get("costMicros")) or 0,
        "conversions": _dec(m.get("conversions")) or Decimal(0),
        "conversions_value": _dec(m.get("conversionsValue")) or Decimal(0),
        "all_conversions": _dec(m.get("allConversions")) or Decimal(0),
        "all_conversions_value": _dec(m.get("allConversionsValue")) or Decimal(0),
    }


def _texts(assets: Any) -> list[str] | None:
    if not isinstance(assets, list):
        return None
    return [a.get("text") for a in assets if isinstance(a, dict) and a.get("text")]


@dataclass(frozen=True)
class Report:
    name: str
    title: str  # shown in the portal and as the export file name
    kind: Kind
    table: Table
    query: str  # GAQL; daily/monthly reports get {start} and {end}
    map_row: Callable[[dict[str, Any]], dict[str, Any] | None]
    # Extra equality filters that identify this report's rows in a shared table.
    scope: dict[str, Any] = field(default_factory=dict)
    # Only fetched when the account has campaigns of one of these channel types
    # (saves API operations, e.g. no asset-group queries without Performance Max).
    # None: always fetched.
    channels: frozenset[str] | None = None

    def applies_to(self, account_channels: set[str]) -> bool:
        """``account_channels`` empty means not known yet: fetch to find out."""
        if self.channels is None or not account_channels:
            return True
        return bool(self.channels & account_channels)

    def gaql(self, start: date | None = None, end: date | None = None) -> str:
        if self.kind == "entity":
            return self.query
        return self.query.format(start=start.isoformat(), end=end.isoformat())


PMAX = frozenset({"PERFORMANCE_MAX"})
SEARCH_LIKE = frozenset({"SEARCH", "DISPLAY"})
SHOPPING_LIKE = frozenset({"SHOPPING", "PERFORMANCE_MAX"})
# Channels that have ad groups (Performance Max has asset groups instead).
WITH_AD_GROUPS = frozenset(
    {
        "SEARCH",
        "DISPLAY",
        "SHOPPING",
        "VIDEO",
        "DEMAND_GEN",
        "MULTI_CHANNEL",
        "LOCAL",
        "SMART",
        "HOTEL",
        "TRAVEL",
        "DISCOVERY",
    }
)

# --- entities -------------------------------------------------------------------


CAMPAIGNS = Report(
    name="campaigns",
    title="Campaigns",
    kind="entity",
    table=t.campaigns,
    query="""SELECT campaign.id, campaign.name, campaign.status,
  campaign.advertising_channel_type, campaign.advertising_channel_sub_type,
  campaign.bidding_strategy_type, campaign_budget.amount_micros
FROM campaign""",
    map_row=lambda r: {
        "campaign_id": _int(g(r, "campaign.id")),
        "name": g(r, "campaign.name"),
        "status": g(r, "campaign.status"),
        "channel_type": g(r, "campaign.advertisingChannelType"),
        "channel_sub_type": g(r, "campaign.advertisingChannelSubType"),
        "bidding_strategy_type": g(r, "campaign.biddingStrategyType"),
        "budget_amount_micros": _int(g(r, "campaignBudget.amountMicros")),
    },
)

AD_GROUPS = Report(
    channels=WITH_AD_GROUPS,
    name="ad_groups",
    title="Ad groups",
    kind="entity",
    table=t.ad_groups,
    query="""SELECT ad_group.id, ad_group.name, ad_group.status, ad_group.type, campaign.id
FROM ad_group""",
    map_row=lambda r: {
        "ad_group_id": _int(g(r, "adGroup.id")),
        "campaign_id": _int(g(r, "campaign.id")),
        "name": g(r, "adGroup.name"),
        "status": g(r, "adGroup.status"),
        "type": g(r, "adGroup.type"),
    },
)

ADS = Report(
    channels=WITH_AD_GROUPS,
    name="ads",
    title="Ads",
    kind="entity",
    table=t.ads,
    query="""SELECT ad_group_ad.ad.id, ad_group_ad.ad.name, ad_group_ad.ad.type,
  ad_group_ad.status, ad_group_ad.ad.final_urls,
  ad_group_ad.ad.responsive_search_ad.headlines,
  ad_group_ad.ad.responsive_search_ad.descriptions,
  ad_group.id, campaign.id
FROM ad_group_ad""",
    map_row=lambda r: {
        "ad_group_id": _int(g(r, "adGroup.id")),
        "ad_id": _int(g(r, "adGroupAd.ad.id")),
        "campaign_id": _int(g(r, "campaign.id")),
        "name": g(r, "adGroupAd.ad.name"),
        "type": g(r, "adGroupAd.ad.type"),
        "status": g(r, "adGroupAd.status"),
        "final_urls": g(r, "adGroupAd.ad.finalUrls"),
        "headlines": _texts(g(r, "adGroupAd.ad.responsiveSearchAd.headlines")),
        "descriptions": _texts(g(r, "adGroupAd.ad.responsiveSearchAd.descriptions")),
    },
)

KEYWORDS = Report(
    channels=SEARCH_LIKE,
    name="keywords",
    title="Keywords",
    kind="entity",
    table=t.keywords,
    query="""SELECT ad_group_criterion.criterion_id, ad_group_criterion.keyword.text,
  ad_group_criterion.keyword.match_type, ad_group_criterion.status,
  ad_group_criterion.negative, ad_group_criterion.quality_info.quality_score,
  ad_group.id, campaign.id
FROM ad_group_criterion
WHERE ad_group_criterion.type = 'KEYWORD'""",
    map_row=lambda r: {
        "ad_group_id": _int(g(r, "adGroup.id")),
        "criterion_id": _int(g(r, "adGroupCriterion.criterionId")),
        "campaign_id": _int(g(r, "campaign.id")),
        "text": g(r, "adGroupCriterion.keyword.text"),
        "match_type": g(r, "adGroupCriterion.keyword.matchType"),
        "status": g(r, "adGroupCriterion.status"),
        "negative": bool(g(r, "adGroupCriterion.negative")),
        "quality_score": _int(g(r, "adGroupCriterion.qualityInfo.qualityScore")),
    },
)

CONVERSION_ACTIONS = Report(
    name="conversion_actions",
    title="Conversion actions",
    kind="entity",
    table=t.conversion_actions,
    query="""SELECT conversion_action.id, conversion_action.name, conversion_action.category,
  conversion_action.type, conversion_action.status, conversion_action.primary_for_goal,
  conversion_action.include_in_conversions_metric, conversion_action.counting_type,
  conversion_action.attribution_model_settings.attribution_model,
  conversion_action.click_through_lookback_window_days,
  conversion_action.view_through_lookback_window_days
FROM conversion_action""",
    map_row=lambda r: {
        "conversion_action_id": _int(g(r, "conversionAction.id")),
        "name": g(r, "conversionAction.name"),
        "category": g(r, "conversionAction.category"),
        "type": g(r, "conversionAction.type"),
        "status": g(r, "conversionAction.status"),
        "primary_for_goal": bool(g(r, "conversionAction.primaryForGoal")),
        "include_in_conversions_metric": g(r, "conversionAction.includeInConversionsMetric"),
        "counting_type": g(r, "conversionAction.countingType"),
        "attribution_model": g(r, "conversionAction.attributionModelSettings.attributionModel"),
        "click_through_lookback_window_days": _int(
            g(r, "conversionAction.clickThroughLookbackWindowDays")
        ),
        "view_through_lookback_window_days": _int(
            g(r, "conversionAction.viewThroughLookbackWindowDays")
        ),
    },
)

ASSET_GROUPS = Report(
    channels=PMAX,
    name="asset_groups",
    title="Asset groups",
    kind="entity",
    table=t.asset_groups,
    query="""SELECT asset_group.id, asset_group.name, asset_group.status, campaign.id
FROM asset_group""",
    map_row=lambda r: {
        "asset_group_id": _int(g(r, "assetGroup.id")),
        "campaign_id": _int(g(r, "campaign.id")),
        "name": g(r, "assetGroup.name"),
        "status": g(r, "assetGroup.status"),
    },
)

# --- daily facts ----------------------------------------------------------------

_WHERE_DATES = "WHERE segments.date BETWEEN '{start}' AND '{end}'"


def _daily(row: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"date": _date(g(row, "segments.date")), **extra, **_metrics(row)}


CAMPAIGN_DAILY = Report(
    name="campaign_daily",
    title="Campaign performance",
    kind="daily",
    table=t.campaign_daily,
    query=f"""SELECT campaign.id, segments.date, {METRIC_FIELDS},
  metrics.search_impression_share, metrics.search_budget_lost_impression_share,
  metrics.search_rank_lost_impression_share
FROM campaign
{_WHERE_DATES}""",
    map_row=lambda r: _daily(
        r,
        campaign_id=_int(g(r, "campaign.id")),
        search_impression_share=_dec(g(r, "metrics.searchImpressionShare")),
        search_budget_lost_impression_share=_dec(g(r, "metrics.searchBudgetLostImpressionShare")),
        search_rank_lost_impression_share=_dec(g(r, "metrics.searchRankLostImpressionShare")),
    ),
)

AD_GROUP_DAILY = Report(
    channels=WITH_AD_GROUPS,
    name="ad_group_daily",
    title="Ad group performance",
    kind="daily",
    table=t.ad_group_daily,
    query=f"""SELECT campaign.id, ad_group.id, segments.date, {METRIC_FIELDS}
FROM ad_group
{_WHERE_DATES}""",
    map_row=lambda r: _daily(
        r, ad_group_id=_int(g(r, "adGroup.id")), campaign_id=_int(g(r, "campaign.id"))
    ),
)

AD_DAILY = Report(
    channels=WITH_AD_GROUPS,
    name="ad_daily",
    title="Ad performance",
    kind="daily",
    table=t.ad_daily,
    query=f"""SELECT campaign.id, ad_group.id, ad_group_ad.ad.id, segments.date, {METRIC_FIELDS}
FROM ad_group_ad
{_WHERE_DATES}""",
    map_row=lambda r: _daily(
        r,
        ad_group_id=_int(g(r, "adGroup.id")),
        ad_id=_int(g(r, "adGroupAd.ad.id")),
        campaign_id=_int(g(r, "campaign.id")),
    ),
)

KEYWORD_DAILY = Report(
    channels=SEARCH_LIKE,
    name="keyword_daily",
    title="Keyword performance",
    kind="daily",
    table=t.keyword_daily,
    query=f"""SELECT campaign.id, ad_group.id, ad_group_criterion.criterion_id, segments.date,
  {METRIC_FIELDS}
FROM keyword_view
{_WHERE_DATES}""",
    map_row=lambda r: _daily(
        r,
        ad_group_id=_int(g(r, "adGroup.id")),
        criterion_id=_int(g(r, "adGroupCriterion.criterionId")),
        campaign_id=_int(g(r, "campaign.id")),
    ),
)

SEARCH_TERM_DAILY = Report(
    channels=SEARCH_LIKE,
    name="search_term_daily",
    title="Search terms",
    kind="daily",
    table=t.search_term_daily,
    query=f"""SELECT campaign.id, ad_group.id, search_term_view.search_term,
  segments.search_term_match_type, segments.date, {METRIC_FIELDS}
FROM search_term_view
{_WHERE_DATES}""",
    map_row=lambda r: _daily(
        r,
        ad_group_id=_int(g(r, "adGroup.id")),
        search_term=g(r, "searchTermView.searchTerm") or "",
        match_type=g(r, "segments.searchTermMatchType") or "UNKNOWN",
        campaign_id=_int(g(r, "campaign.id")),
    ),
)


def _conversion_action_id(resource_name: Any) -> int | None:
    """customers/123/conversionActions/456 -> 456."""
    if not resource_name:
        return None
    return _int(str(resource_name).rsplit("/", 1)[-1])


def _conversion_metrics(row: dict[str, Any]) -> dict[str, Any]:
    m = _metrics(row)
    return {
        k: m[k]
        for k in ("conversions", "conversions_value", "all_conversions", "all_conversions_value")
    }


# Which conversion actions the conversions came from (leads, calls, purchases...).
# Google allows only conversion metrics with this segment and leaves out rows with
# no conversions at all.
CONVERSION_ACTION_DAILY = Report(
    name="conversion_action_daily",
    title="Conversions by conversion action",
    kind="daily",
    table=t.conversion_action_daily,
    query="""SELECT campaign.id, segments.conversion_action, segments.date,
  metrics.conversions, metrics.conversions_value,
  metrics.all_conversions, metrics.all_conversions_value
FROM campaign
WHERE segments.date BETWEEN '{start}' AND '{end}'""",
    map_row=lambda r: {
        "date": _date(g(r, "segments.date")),
        "campaign_id": _int(g(r, "campaign.id")),
        "conversion_action_id": _conversion_action_id(g(r, "segments.conversionAction")),
        **_conversion_metrics(r),
    },
)


def _segment(segment_type: str, path: str, prefix: str = "") -> Callable:
    def mapper(r: dict[str, Any]) -> dict[str, Any] | None:
        value = g(r, path)
        if value is None:
            return None
        return _daily(
            r,
            campaign_id=_int(g(r, "campaign.id")),
            segment_type=segment_type,
            segment_value=f"{prefix}{value}",
        )

    return mapper


DEVICE_DAILY = Report(
    name="device_daily",
    title="Device breakdown",
    kind="daily",
    table=t.campaign_segment_daily,
    scope={"segment_type": "device"},
    query=f"""SELECT campaign.id, segments.device, segments.date, {METRIC_FIELDS}
FROM campaign
{_WHERE_DATES}""",
    map_row=_segment("device", "segments.device"),
)

HOUR_DAILY = Report(
    name="hour_daily",
    title="Hour of day breakdown",
    kind="daily",
    table=t.campaign_segment_daily,
    scope={"segment_type": "hour"},
    query=f"""SELECT campaign.id, segments.hour, segments.date, {METRIC_FIELDS}
FROM campaign
{_WHERE_DATES}""",
    map_row=_segment("hour", "segments.hour"),
)

# Where people were (not "interested in"), so rows are not counted twice.
COUNTRY_DAILY = Report(
    name="country_daily",
    title="Country breakdown",
    kind="daily",
    table=t.campaign_segment_daily,
    scope={"segment_type": "country"},
    query=f"""SELECT campaign.id, geographic_view.country_criterion_id, segments.date,
  {METRIC_FIELDS}
FROM geographic_view
{_WHERE_DATES} AND geographic_view.location_type = 'LOCATION_OF_PRESENCE'""",
    # Stored as the geo target constant id, e.g. 2840 = United States.
    map_row=_segment("country", "geographicView.countryCriterionId"),
)

ASSET_GROUP_DAILY = Report(
    channels=PMAX,
    name="asset_group_daily",
    title="Performance Max asset groups",
    kind="daily",
    table=t.asset_group_daily,
    query=f"""SELECT campaign.id, asset_group.id, segments.date, {METRIC_FIELDS}
FROM asset_group
{_WHERE_DATES}""",
    map_row=lambda r: _daily(
        r, asset_group_id=_int(g(r, "assetGroup.id")), campaign_id=_int(g(r, "campaign.id"))
    ),
)

PRODUCT_DAILY = Report(
    channels=SHOPPING_LIKE,
    name="product_daily",
    title="Products (Shopping and Performance Max)",
    kind="daily",
    table=t.product_daily,
    query=f"""SELECT campaign.id, segments.product_item_id, segments.product_title,
  segments.product_brand, segments.date, {METRIC_FIELDS}
FROM shopping_performance_view
{_WHERE_DATES}""",
    map_row=lambda r: _daily(
        r,
        campaign_id=_int(g(r, "campaign.id")),
        product_item_id=g(r, "segments.productItemId") or "",
        product_title=g(r, "segments.productTitle"),
        product_brand=g(r, "segments.productBrand"),
    ),
)

# --- monthly (older than Google's daily window) ---------------------------------

CAMPAIGN_MONTHLY = Report(
    name="campaign_monthly",
    title="Campaign performance by month",
    kind="monthly",
    table=t.campaign_monthly,
    query=f"""SELECT campaign.id, segments.month, {METRIC_FIELDS}
FROM campaign
WHERE segments.month BETWEEN '{{start}}' AND '{{end}}'""",
    map_row=lambda r: {
        "month": _date(g(r, "segments.month")),
        "campaign_id": _int(g(r, "campaign.id")),
        **_metrics(r),
    },
)

ENTITY_REPORTS = [CAMPAIGNS, AD_GROUPS, ADS, KEYWORDS, CONVERSION_ACTIONS, ASSET_GROUPS]
DAILY_REPORTS = [
    CAMPAIGN_DAILY,
    CONVERSION_ACTION_DAILY,
    AD_GROUP_DAILY,
    AD_DAILY,
    KEYWORD_DAILY,
    SEARCH_TERM_DAILY,
    DEVICE_DAILY,
    HOUR_DAILY,
    COUNTRY_DAILY,
    ASSET_GROUP_DAILY,
    PRODUCT_DAILY,
]
MONTHLY_REPORTS = [CAMPAIGN_MONTHLY]
REPORTS: dict[str, Report] = {
    r.name: r for r in [*ENTITY_REPORTS, *DAILY_REPORTS, *MONTHLY_REPORTS]
}
