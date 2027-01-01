"""Shopify tables (migration 0013): the connected store and what it sold."""

from __future__ import annotations

import uuid
from datetime import date, datetime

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
from sqlalchemy.orm import Mapped, mapped_column

from getmatics.tenancy.models import Base, Timestamps

PROVIDER = "shopify"


class ShopifyStore(Timestamps, Base):
    __tablename__ = "shopify_stores"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    integration_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("integrations.id", ondelete="CASCADE"), unique=True
    )
    shop_domain: Mapped[str] = mapped_column(Text)
    name: Mapped[str | None] = mapped_column(Text)
    currency_code: Mapped[str | None] = mapped_column(String(3))
    time_zone: Mapped[str | None] = mapped_column(Text)
    # Which Shopify app the store connected through (its own single-store app or the
    # default app); the token refresh needs the same app's secret.
    client_id: Mapped[str] = mapped_column(Text)
    history_months: Mapped[int] = mapped_column(Integer, default=6)
    history_done: Mapped[bool] = mapped_column(Boolean, default=False)
    history_from: Mapped[date | None] = mapped_column(Date)
    # Count Shopify test orders in sales figures (off: real sales only).
    include_test_orders: Mapped[bool] = mapped_column(Boolean, default=False)
    # Orders updated at or after this time are fetched by the next refresh.
    orders_cursor: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    orders_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    products_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    customers_count: Mapped[int | None] = mapped_column(Integer)
    # The Shopify bulk export in progress, if any.
    bulk_operation_id: Mapped[str | None] = mapped_column(Text)
    bulk_kind: Mapped[str | None] = mapped_column(String(16))  # history | orders | products
    bulk_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    bulk_cursor: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)


md = Base.metadata


def _owner() -> list[Column]:
    return [
        Column(
            "workspace_id", Uuid, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
        ),
        Column(
            "store_id",
            Uuid,
            ForeignKey("shopify_stores.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    ]


def _money(name: str) -> Column:
    return Column(name, Numeric(16, 2), nullable=False, server_default="0")


orders = Table(
    "shop_orders",
    md,
    *_owner(),
    Column("order_id", BigInteger, primary_key=True),
    Column("name", Text),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("processed_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("cancelled_at", DateTime(timezone=True)),
    Column("order_date", Date, nullable=False),
    Column("test", Boolean, nullable=False, server_default="false"),
    Column("financial_status", String(32)),
    Column("source_name", Text),
    _money("subtotal"),
    _money("discounts"),
    _money("shipping"),
    _money("tax"),
    _money("total"),
    _money("refunded"),
    Column("customer_id", BigInteger),
    Column("country_code", String(2)),
    Column("region_code", String(8)),
    Column("utm_source", Text),
    Column("utm_medium", Text),
    Column("utm_campaign", Text),
    Column("referrer_source", Text),
    Column("synced_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

order_lines = Table(
    "shop_order_lines",
    md,
    *_owner(),
    Column("line_id", BigInteger, primary_key=True),
    Column("order_id", BigInteger, nullable=False),
    Column("product_id", BigInteger),
    Column("variant_id", BigInteger),
    Column("title", Text),
    Column("sku", Text),
    Column("quantity", Integer, nullable=False, server_default="0"),
    _money("gross"),
    _money("net"),
)

refunds = Table(
    "shop_refunds",
    md,
    *_owner(),
    Column("refund_id", BigInteger, primary_key=True),
    Column("order_id", BigInteger, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("refund_date", Date, nullable=False),
    _money("amount"),
)

products = Table(
    "shop_products",
    md,
    *_owner(),
    Column("product_id", BigInteger, primary_key=True),
    Column("title", Text),
    Column("status", String(16)),
    Column("vendor", Text),
    Column("product_type", Text),
    Column("synced_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

variants = Table(
    "shop_variants",
    md,
    *_owner(),
    Column("variant_id", BigInteger, primary_key=True),
    Column("product_id", BigInteger),
    Column("title", Text),
    Column("sku", Text),
    Column("price", Numeric(16, 2)),
    Column("unit_cost", Numeric(16, 2)),
    Column("synced_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

DATA_TABLES = [order_lines, refunds, orders, products, variants]
