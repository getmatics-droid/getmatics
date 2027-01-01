"""Plans paid through Shopify: subscriptions says who takes the payment and, for Shopify,
which store is charged. The id column is no longer Stripe's alone.

Revision ID: 0022_shopify_billing
Revises: 0021_billing
Create Date: 2026-12-31
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0022_shopify_billing"
down_revision: str | None = "0021_billing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE subscriptions RENAME COLUMN stripe_subscription_id TO subscription_id;
        ALTER TABLE subscriptions
          ADD COLUMN provider VARCHAR(16) DEFAULT 'stripe' NOT NULL
            CHECK (provider IN ('stripe', 'shopify')),
          ADD COLUMN shop_domain TEXT;
        CREATE INDEX ix_subscriptions_shop ON subscriptions (shop_domain)
          WHERE shop_domain IS NOT NULL;
    """)


def downgrade() -> None:
    op.execute("""
        DELETE FROM subscriptions WHERE provider = 'shopify';
        ALTER TABLE subscriptions DROP COLUMN shop_domain, DROP COLUMN provider;
        ALTER TABLE subscriptions RENAME COLUMN subscription_id TO stripe_subscription_id;
    """)
