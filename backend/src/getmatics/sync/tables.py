"""Synced Google Ads data and sync bookkeeping, as SQLAlchemy Core tables.

Every table carries workspace_id (Row Level Security: members read, only system
sessions write) and ad_account_id. Raw counts only; ratios are computed at query
time. Dates are the ad account's own reporting dates, in its time zone.
"""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Table,
    Text,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB

from getmatics.tenancy.models import Base

md = Base.metadata


def _owner() -> list[Column]:
    return [
        Column(
            "workspace_id", Uuid, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
        ),
        Column(
            "ad_account_id",
            Uuid,
            ForeignKey("ad_accounts.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    ]


def _metrics() -> list[Column]:
    return [
        Column("impressions", BigInteger, nullable=False, server_default="0"),
        Column("clicks", BigInteger, nullable=False, server_default="0"),
        Column("cost_micros", BigInteger, nullable=False, server_default="0"),
        Column("conversions", Numeric(20, 6), nullable=False, server_default="0"),
        Column("conversions_value", Numeric(20, 6), nullable=False, server_default="0"),
        Column("all_conversions", Numeric(20, 6), nullable=False, server_default="0"),
        Column("all_conversions_value", Numeric(20, 6), nullable=False, server_default="0"),
    ]


def _synced_at() -> Column:
    return Column("synced_at", DateTime(timezone=True), nullable=False, server_default=func.now())


# --- entities (current state) ---------------------------------------------------

campaigns = Table(
    "gads_campaigns",
    md,
    *_owner(),
    Column("campaign_id", BigInteger, primary_key=True),
    Column("name", Text),
    Column("status", String(32)),
    Column("channel_type", String(64)),
    Column("channel_sub_type", String(64)),
    Column("bidding_strategy_type", String(64)),
    Column("budget_amount_micros", BigInteger),
    _synced_at(),
)

ad_groups = Table(
    "gads_ad_groups",
    md,
    *_owner(),
    Column("ad_group_id", BigInteger, primary_key=True),
    Column("campaign_id", BigInteger),
    Column("name", Text),
    Column("status", String(32)),
    Column("type", String(64)),
    _synced_at(),
)

ads = Table(
    "gads_ads",
    md,
    *_owner(),
    Column("ad_group_id", BigInteger, primary_key=True),
    Column("ad_id", BigInteger, primary_key=True),
    Column("campaign_id", BigInteger),
    Column("name", Text),
    Column("type", String(64)),
    Column("status", String(32)),
    Column("final_urls", JSONB),
    Column("headlines", JSONB),
    Column("descriptions", JSONB),
    _synced_at(),
)

keywords = Table(
    "gads_keywords",
    md,
    *_owner(),
    Column("ad_group_id", BigInteger, primary_key=True),
    Column("criterion_id", BigInteger, primary_key=True),
    Column("campaign_id", BigInteger),
    Column("text", Text),
    Column("match_type", String(32)),
    Column("status", String(32)),
    Column("negative", Boolean),
    Column("quality_score", Integer),
    _synced_at(),
)

conversion_actions = Table(
    "gads_conversion_actions",
    md,
    *_owner(),
    Column("conversion_action_id", BigInteger, primary_key=True),
    Column("name", Text),
    Column("category", String(64)),
    Column("type", String(64)),
    Column("status", String(32)),
    Column("primary_for_goal", Boolean),
    # Settings that decide what the "Conversions" column counts and how it is credited.
    Column("include_in_conversions_metric", Boolean),
    Column("counting_type", String(32)),
    Column("attribution_model", String(64)),
    Column("click_through_lookback_window_days", Integer),
    Column("view_through_lookback_window_days", Integer),
    _synced_at(),
)

asset_groups = Table(
    "gads_asset_groups",
    md,
    *_owner(),
    Column("asset_group_id", BigInteger, primary_key=True),
    Column("campaign_id", BigInteger),
    Column("name", Text),
    Column("status", String(32)),
    _synced_at(),
)

# --- daily facts ----------------------------------------------------------------

campaign_daily = Table(
    "gads_campaign_daily",
    md,
    *_owner(),
    Column("date", Date, primary_key=True),
    Column("campaign_id", BigInteger, primary_key=True),
    *_metrics(),
    Column("search_impression_share", Numeric(7, 4)),
    Column("search_budget_lost_impression_share", Numeric(7, 4)),
    Column("search_rank_lost_impression_share", Numeric(7, 4)),
)

# Conversions per campaign and conversion action. Google allows only conversion
# metrics with this segment (no clicks, impressions or cost).
conversion_action_daily = Table(
    "gads_conversion_action_daily",
    md,
    *_owner(),
    Column("date", Date, primary_key=True),
    Column("campaign_id", BigInteger, primary_key=True),
    Column("conversion_action_id", BigInteger, primary_key=True),
    Column("conversions", Numeric(20, 6), nullable=False, server_default="0"),
    Column("conversions_value", Numeric(20, 6), nullable=False, server_default="0"),
    Column("all_conversions", Numeric(20, 6), nullable=False, server_default="0"),
    Column("all_conversions_value", Numeric(20, 6), nullable=False, server_default="0"),
)

ad_group_daily = Table(
    "gads_ad_group_daily",
    md,
    *_owner(),
    Column("date", Date, primary_key=True),
    Column("ad_group_id", BigInteger, primary_key=True),
    Column("campaign_id", BigInteger, nullable=False),
    *_metrics(),
)

ad_daily = Table(
    "gads_ad_daily",
    md,
    *_owner(),
    Column("date", Date, primary_key=True),
    Column("ad_group_id", BigInteger, primary_key=True),
    Column("ad_id", BigInteger, primary_key=True),
    Column("campaign_id", BigInteger, nullable=False),
    *_metrics(),
)

keyword_daily = Table(
    "gads_keyword_daily",
    md,
    *_owner(),
    Column("date", Date, primary_key=True),
    Column("ad_group_id", BigInteger, primary_key=True),
    Column("criterion_id", BigInteger, primary_key=True),
    Column("campaign_id", BigInteger, nullable=False),
    *_metrics(),
)

search_term_daily = Table(
    "gads_search_term_daily",
    md,
    *_owner(),
    Column("date", Date, primary_key=True),
    Column("ad_group_id", BigInteger, primary_key=True),
    Column("search_term", Text, primary_key=True),
    Column("match_type", String(32), primary_key=True),
    Column("campaign_id", BigInteger, nullable=False),
    *_metrics(),
)

# Device, country and hour-of-day breakdowns per campaign. Day of week comes from
# gads_campaign_daily.date, so it needs no table.
campaign_segment_daily = Table(
    "gads_campaign_segment_daily",
    md,
    *_owner(),
    Column("date", Date, primary_key=True),
    Column("campaign_id", BigInteger, primary_key=True),
    Column("segment_type", String(16), primary_key=True),  # device | country | hour
    Column("segment_value", String(64), primary_key=True),
    *_metrics(),
)

asset_group_daily = Table(
    "gads_asset_group_daily",
    md,
    *_owner(),
    Column("date", Date, primary_key=True),
    Column("asset_group_id", BigInteger, primary_key=True),
    Column("campaign_id", BigInteger, nullable=False),
    *_metrics(),
)

product_daily = Table(
    "gads_product_daily",
    md,
    *_owner(),
    Column("date", Date, primary_key=True),
    Column("campaign_id", BigInteger, primary_key=True),
    Column("product_item_id", Text, primary_key=True),
    Column("product_title", Text),
    Column("product_brand", Text),
    *_metrics(),
)

# Older than Google's 37-month daily window: monthly totals per campaign.
campaign_monthly = Table(
    "gads_campaign_monthly",
    md,
    *_owner(),
    Column("month", Date, primary_key=True),  # first day of the month
    Column("campaign_id", BigInteger, primary_key=True),
    *_metrics(),
)

# --- sync bookkeeping -----------------------------------------------------------

sync_jobs = Table(
    "sync_jobs",
    md,
    Column("id", Uuid, primary_key=True),
    Column("workspace_id", Uuid, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
    Column("ad_account_id", Uuid, ForeignKey("ad_accounts.id", ondelete="CASCADE"), nullable=False),
    Column("report", String(48), nullable=False),
    Column("kind", String(16), nullable=False),  # entities | recent | backfill | monthly
    Column("date_from", Date, nullable=False),
    Column("date_to", Date, nullable=False),
    # queued | running | done | failed | cancelled
    Column("status", String(16), nullable=False, server_default="queued"),
    Column("priority", Integer, nullable=False, server_default="5"),
    Column("attempts", Integer, nullable=False, server_default="0"),
    Column("run_after", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("rows", Integer),
    Column("last_error", Text),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("started_at", DateTime(timezone=True)),
    Column("finished_at", DateTime(timezone=True)),
)

data_coverage = Table(
    "data_coverage",
    md,
    *_owner(),
    Column("report", String(48), primary_key=True),
    Column("first_date", Date, nullable=False),
    Column("last_date", Date, nullable=False),
    Column("last_synced_at", DateTime(timezone=True), nullable=False),
)

# Google Ads API requests per UTC day (Explorer access allows 2,880 operations a day
# per Cloud project). Not tenant data: no workspace_id, no RLS.
api_usage = Table(
    "api_usage",
    md,
    Column("day", Date, primary_key=True),
    Column("provider", String(32), primary_key=True),
    Column("operations", Integer, nullable=False, server_default="0"),
)

# When each scheduled planning mode last ran (intraday, daily, weekly).
sync_schedule = Table(
    "sync_schedule",
    md,
    Column("mode", String(16), primary_key=True),
    Column("last_planned_at", DateTime(timezone=True), nullable=False),
)

TENANT_TABLES = [
    campaigns,
    ad_groups,
    ads,
    keywords,
    conversion_actions,
    asset_groups,
    campaign_daily,
    conversion_action_daily,
    ad_group_daily,
    ad_daily,
    keyword_daily,
    search_term_daily,
    campaign_segment_daily,
    asset_group_daily,
    product_daily,
    campaign_monthly,
    sync_jobs,
    data_coverage,
]
