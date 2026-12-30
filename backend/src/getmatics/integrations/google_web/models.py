"""Tables for Google Analytics 4 and Search Console (migration 0015)."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Table,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from getmatics.tenancy.models import Base, Timestamps

GA_PROVIDER = "google_analytics"
GSC_PROVIDER = "search_console"

# Product name in URLs and the API <-> integration provider <-> web_sources.kind
PRODUCTS = {"analytics": (GA_PROVIDER, "ga4"), "search_console": (GSC_PROVIDER, "gsc")}
KIND_PROVIDER = {"ga4": GA_PROVIDER, "gsc": GSC_PROVIDER}
PROVIDER_KIND = {GA_PROVIDER: "ga4", GSC_PROVIDER: "gsc"}

# Search Console keeps 16 months of data; GA4 keeps aggregated data for as long as
# the property exists (retention settings only limit explorations).
MAX_HISTORY = {"ga4": 48, "gsc": 16}


class WebSource(Timestamps, Base):
    __tablename__ = "web_sources"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    integration_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("integrations.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(8))  # ga4 | gsc
    # GA4: the numeric property id. Search Console: the site URL as Google lists it
    # (https://www.example.com/ or sc-domain:example.com).
    external_id: Mapped[str] = mapped_column(Text)
    name: Mapped[str | None] = mapped_column(Text)
    account_name: Mapped[str | None] = mapped_column(Text)
    currency_code: Mapped[str | None] = mapped_column(String(3))
    time_zone: Mapped[str | None] = mapped_column(Text)
    history_months: Mapped[int] = mapped_column(Integer, default=6)
    history_done: Mapped[bool] = mapped_column(Boolean, default=False)
    # Days from here to today are imported (NULL: nothing yet).
    history_from: Mapped[date | None] = mapped_column(Date)
    # When recent days were last refreshed (NULL: refresh on the next sync step).
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)


md = Base.metadata


def _owner() -> list[Column]:
    return [
        Column(
            "workspace_id", Uuid, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
        ),
        Column(
            "source_id", Uuid, ForeignKey("web_sources.id", ondelete="CASCADE"), primary_key=True
        ),
        Column("day", Date, primary_key=True),
    ]


def _ga() -> list[Column]:
    return [
        Column("sessions", BigInteger, nullable=False, server_default="0"),
        Column("engaged_sessions", BigInteger, nullable=False, server_default="0"),
        Column("new_users", BigInteger, nullable=False, server_default="0"),
        Column("key_events", Numeric(18, 2), nullable=False, server_default="0"),
        Column("transactions", BigInteger, nullable=False, server_default="0"),
        Column("revenue", Numeric(18, 2), nullable=False, server_default="0"),
    ]


def _gsc() -> list[Column]:
    return [
        Column("clicks", BigInteger, nullable=False, server_default="0"),
        Column("impressions", BigInteger, nullable=False, server_default="0"),
        Column("position_sum", Float, nullable=False, server_default="0"),
    ]


ga_daily = Table(
    "ga_daily",
    md,
    *_owner(),
    *_ga(),
    Column("total_users", BigInteger, nullable=False, server_default="0"),
    Column("page_views", BigInteger, nullable=False, server_default="0"),
    Column("engagement_seconds", Float, nullable=False, server_default="0"),
)
ga_channel_daily = Table(
    "ga_channel_daily",
    md,
    *_owner(),
    Column("channel", Text, primary_key=True),
    Column("source_medium", Text, primary_key=True),
    *_ga(),
)
ga_page_daily = Table(
    "ga_page_daily", md, *_owner(), Column("page", Text, primary_key=True), *_ga()
)
gsc_daily = Table("gsc_daily", md, *_owner(), *_gsc())
gsc_query_daily = Table(
    "gsc_query_daily", md, *_owner(), Column("query", Text, primary_key=True), *_gsc()
)
gsc_page_daily = Table(
    "gsc_page_daily", md, *_owner(), Column("page", Text, primary_key=True), *_gsc()
)

GA_TABLES = [ga_daily, ga_channel_daily, ga_page_daily]
GSC_TABLES = [gsc_daily, gsc_query_daily, gsc_page_daily]
