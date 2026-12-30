"""Billing tables (system sessions only, see migration 0021)."""

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, String, Table, Text, Uuid, func

from getmatics.tenancy.models import Base

billing_customers = Table(
    "billing_customers",
    Base.metadata,
    Column("organization_id", Uuid, ForeignKey("organizations.id"), primary_key=True),
    Column("livemode", Boolean, primary_key=True),
    Column("stripe_customer_id", Text, nullable=False, unique=True),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

subscriptions = Table(
    "subscriptions",
    Base.metadata,
    Column("stripe_subscription_id", Text, primary_key=True),
    Column("workspace_id", Uuid, ForeignKey("workspaces.id"), nullable=False),
    Column("livemode", Boolean, nullable=False),
    Column("status", String(32), nullable=False),
    Column("billing_interval", String(8)),  # month | year
    Column("period_end", DateTime(timezone=True)),
    Column("ends_at", DateTime(timezone=True)),  # set when it is cancelled for a date
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)
