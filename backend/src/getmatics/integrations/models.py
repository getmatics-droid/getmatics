"""Integration tables: a connection to a platform (Google logins are shared by an
organization's workspaces, a Meta login belongs to one workspace), its encrypted
credential, and the ad accounts it can reach. Each ad account belongs to at most one
workspace (``workspace_id``; NULL while unassigned)."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from getmatics.tenancy.models import Base, Timestamps


class IntegrationStatus(StrEnum):
    CONNECTED = "connected"  # credential works and at least the account list loaded
    NEEDS_RECONNECT = "needs_reconnect"  # Google refused the refresh token (revoked/expired)
    ERROR = "error"  # credential works but Google Ads refused, e.g. no API access yet
    DISCONNECTED = "disconnected"  # the user disconnected; credential deleted


integration_status_enum = Enum(
    IntegrationStatus,
    name="integration_status",
    values_callable=lambda e: [m.value for m in e],
    create_type=False,
)

# Integration.provider values. "demo" marks sample data made by getmatics.demo_data
# (for the ChatGPT directory reviewer and product demos): nothing is synced for it.
GOOGLE_ADS_PROVIDER = "google_ads"
META_ADS_PROVIDER = "meta_ads"
DEMO_PROVIDER = "demo"
# AdAccount.platform values: which ad platform the account is on.
AD_PLATFORMS = (GOOGLE_ADS_PROVIDER, META_ADS_PROVIDER)
PLATFORM_NAMES = {GOOGLE_ADS_PROVIDER: "Google Ads", META_ADS_PROVIDER: "Meta Ads"}

DEFAULT_HISTORY_MONTHS = 6
MAX_DAILY_HISTORY_MONTHS = 37  # Google keeps daily data for 37 months (since June 2026)
MAX_HISTORY_MONTHS = 48  # beyond 37 months: monthly totals only
MAX_META_HISTORY_MONTHS = 37  # Meta's Insights API reaches back 37 months


class Integration(Timestamps, Base):
    __tablename__ = "integrations"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    # Meta Ads logins belong to the workspace they were connected in. NULL: shared by
    # the organization's workspaces (Google logins) or tied to one by its own table.
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    provider: Mapped[str] = mapped_column(String(32))
    status: Mapped[IntegrationStatus] = mapped_column(integration_status_enum)
    external_user_email: Mapped[str | None] = mapped_column(Text)
    connected_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accounts_refreshed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Safe to show the user: our own wording, never raw Google responses or tokens.
    last_error: Mapped[str | None] = mapped_column(Text)


class IntegrationCredential(Timestamps, Base):
    """Only reachable from system sessions (sync jobs, the OAuth callback after its
    own permission check). Tenant sessions cannot read it, even for their own rows."""

    __tablename__ = "integration_credentials"

    integration_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("integrations.id", ondelete="CASCADE"), primary_key=True
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    # Google: the refresh token. Meta: the access token itself (system-user tokens do
    # not expire; user tokens last about 60 days, see expires_at).
    refresh_token_encrypted: Mapped[bytes] = mapped_column(LargeBinary)
    scopes: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AdAccount(Timestamps, Base):
    __tablename__ = "ad_accounts"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    # The workspace the account belongs to. NULL: in the organization's catalog only.
    # With selected=False and a workspace: it was removed there; its history stays.
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    integration_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("integrations.id", ondelete="CASCADE"), index=True
    )
    # google_ads or meta_ads (the login's provider; sample data counts as Google Ads).
    platform: Mapped[str] = mapped_column(String(16), default=GOOGLE_ADS_PROVIDER)
    # Google: the customer id. Meta: the ad account id (the digits after "act_").
    customer_id: Mapped[int] = mapped_column(BigInteger)
    # Sent as login-customer-id: the directly accessible account (often the manager)
    # through which we reach this one.
    login_customer_id: Mapped[int] = mapped_column(BigInteger)
    manager_customer_id: Mapped[int | None] = mapped_column(BigInteger)
    # Meta: the business portfolio's name (manager_customer_id is its id).
    manager_name: Mapped[str | None] = mapped_column(Text)
    name: Mapped[str | None] = mapped_column(Text)
    currency_code: Mapped[str | None] = mapped_column(String(3))
    time_zone: Mapped[str | None] = mapped_column(Text)
    is_manager: Mapped[bool] = mapped_column(Boolean, default=False)
    is_test_account: Mapped[bool] = mapped_column(Boolean, default=False)
    google_status: Mapped[str | None] = mapped_column(String(32))
    level: Mapped[int] = mapped_column(Integer, default=0)
    # False when the last account refresh no longer found it (access removed).
    accessible: Mapped[bool] = mapped_column(Boolean, default=True)
    selected: Mapped[bool] = mapped_column(Boolean, default=False)
    history_months: Mapped[int] = mapped_column(Integer, default=DEFAULT_HISTORY_MONTHS)
    # True: the historical import is paused (recent data keeps syncing).
    history_paused: Mapped[bool] = mapped_column(Boolean, default=False)
    # Meta only: the action types counted as "Conversions" (None: the default set).
    conversion_events: Mapped[list[str] | None] = mapped_column(JSONB)
