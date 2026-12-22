"""Meta Ads (Facebook and Instagram ads) next to Google Ads.

Meta ad accounts are rows in ad_accounts like Google Ads accounts, with platform
'meta_ads'; their campaigns, ad sets (as ad groups), ads and daily figures go in the
same gads_* tables, so every report, insight, goal and AI tool covers both.

ad_accounts.platform        'google_ads' or 'meta_ads' (copied from the login's provider)
ad_accounts.manager_name    Meta: the business portfolio the account was found through
ad_accounts.conversion_events  Meta only: the Meta action types counted as
                            "Conversions" (NULL: purchases and leads)
integration_credentials.expires_at  when the stored token stops working (Meta user
                            tokens last about 60 days; NULL: does not expire)

Revision ID: 0016_meta_ads
Revises: 0015_web_sources
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0016_meta_ads"
down_revision: str | None = "0015_web_sources"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "ad_accounts",
        sa.Column(
            "platform", sa.String(16), nullable=False, server_default=sa.text("'google_ads'")
        ),
    )
    op.execute(
        "ALTER TABLE ad_accounts ADD CONSTRAINT ad_accounts_platform "
        "CHECK (platform IN ('google_ads', 'meta_ads'))"
    )
    op.add_column("ad_accounts", sa.Column("manager_name", sa.Text()))
    op.add_column("ad_accounts", sa.Column("conversion_events", postgresql.JSONB()))
    op.add_column(
        "integration_credentials", sa.Column("expires_at", sa.DateTime(timezone=True))
    )


def downgrade() -> None:
    op.drop_column("integration_credentials", "expires_at")
    op.drop_column("ad_accounts", "conversion_events")
    op.drop_column("ad_accounts", "manager_name")
    op.execute("ALTER TABLE ad_accounts DROP CONSTRAINT ad_accounts_platform")
    op.drop_column("ad_accounts", "platform")
