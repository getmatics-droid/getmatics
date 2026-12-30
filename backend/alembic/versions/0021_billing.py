"""Paid plans: Stripe customers (one per organization) and subscriptions (one per
workspace). What Stripe says is copied here by webhooks; getmatics.billing.plans reads
it to decide what a workspace may use. ``livemode`` keeps test and real payments apart.
credit_usage counts in-app questions on the Free plan per week; referral_accounts holds
each person's referral code and earned credits.
Only system sessions may touch these tables.

Revision ID: 0021_billing
Revises: 0020_business_costs
Create Date: 2026-12-30
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0021_billing"
down_revision: str | None = "0020_business_costs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE = """
CREATE TABLE billing_customers (
    organization_id UUID NOT NULL REFERENCES organizations (id) ON DELETE CASCADE,
    livemode BOOLEAN NOT NULL,
    stripe_customer_id TEXT NOT NULL UNIQUE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (organization_id, livemode)
);
CREATE TABLE subscriptions (
    stripe_subscription_id TEXT PRIMARY KEY,
    workspace_id UUID NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    livemode BOOLEAN NOT NULL,
    status VARCHAR(32) NOT NULL,
    billing_interval VARCHAR(8),
    period_end TIMESTAMP WITH TIME ZONE,
    ends_at TIMESTAMP WITH TIME ZONE,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL
);
CREATE INDEX ix_subscriptions_workspace ON subscriptions (workspace_id);
CREATE TABLE credit_usage (
    user_id UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    week DATE NOT NULL,
    used INTEGER NOT NULL,
    PRIMARY KEY (user_id, week)
);
CREATE TABLE referral_accounts (
    user_id UUID PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    code TEXT NOT NULL UNIQUE,
    credits INTEGER DEFAULT 0 NOT NULL CHECK (credits >= 0)
);
CREATE TABLE referrals (
    referred_user_id UUID PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    referrer_user_id UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    rewarded_at TIMESTAMP WITH TIME ZONE,
    CHECK (referred_user_id <> referrer_user_id)
);
CREATE INDEX ix_referrals_referrer ON referrals (referrer_user_id);
"""

TABLES = ("billing_customers", "subscriptions", "credit_usage", "referral_accounts", "referrals")


def upgrade() -> None:
    op.execute(UPGRADE)
    for table in TABLES:
        op.execute(f"""
            ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
            ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
            CREATE POLICY {table}_system ON {table}
              USING (app_rls_bypass()) WITH CHECK (app_rls_bypass());
        """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS " + ", ".join(TABLES))
