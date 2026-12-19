"""Sync engine: synced Google Ads tables, job queue, coverage, API usage.

The DDL is written out (not generated from the models) so this migration stays
fixed when the models change later.

Revision ID: 0003_sync_engine
Revises: 0002_google_ads_connection
Create Date: 2026-12-08
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003_sync_engine"
down_revision: str | None = "0002_google_ads_connection"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TENANT_TABLES = [
    "gads_campaigns",
    "gads_ad_groups",
    "gads_ads",
    "gads_keywords",
    "gads_conversion_actions",
    "gads_asset_groups",
    "gads_campaign_daily",
    "gads_ad_group_daily",
    "gads_ad_daily",
    "gads_keyword_daily",
    "gads_search_term_daily",
    "gads_campaign_segment_daily",
    "gads_asset_group_daily",
    "gads_product_daily",
    "gads_campaign_monthly",
    "sync_jobs",
    "data_coverage",
]

DDL = """
CREATE TABLE gads_campaigns (
    workspace_id UUID NOT NULL,
    ad_account_id UUID NOT NULL,
    campaign_id BIGINT NOT NULL,
    name TEXT,
    status VARCHAR(32),
    channel_type VARCHAR(64),
    channel_sub_type VARCHAR(64),
    bidding_strategy_type VARCHAR(64),
    budget_amount_micros BIGINT,
    synced_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (ad_account_id, campaign_id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    FOREIGN KEY(ad_account_id) REFERENCES ad_accounts (id) ON DELETE CASCADE
);

CREATE TABLE gads_ad_groups (
    workspace_id UUID NOT NULL,
    ad_account_id UUID NOT NULL,
    ad_group_id BIGINT NOT NULL,
    campaign_id BIGINT,
    name TEXT,
    status VARCHAR(32),
    type VARCHAR(64),
    synced_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (ad_account_id, ad_group_id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    FOREIGN KEY(ad_account_id) REFERENCES ad_accounts (id) ON DELETE CASCADE
);

CREATE TABLE gads_ads (
    workspace_id UUID NOT NULL,
    ad_account_id UUID NOT NULL,
    ad_group_id BIGINT NOT NULL,
    ad_id BIGINT NOT NULL,
    campaign_id BIGINT,
    name TEXT,
    type VARCHAR(64),
    status VARCHAR(32),
    final_urls JSONB,
    headlines JSONB,
    descriptions JSONB,
    synced_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (ad_account_id, ad_group_id, ad_id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    FOREIGN KEY(ad_account_id) REFERENCES ad_accounts (id) ON DELETE CASCADE
);

CREATE TABLE gads_keywords (
    workspace_id UUID NOT NULL,
    ad_account_id UUID NOT NULL,
    ad_group_id BIGINT NOT NULL,
    criterion_id BIGINT NOT NULL,
    campaign_id BIGINT,
    text TEXT,
    match_type VARCHAR(32),
    status VARCHAR(32),
    negative BOOLEAN,
    quality_score INTEGER,
    synced_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (ad_account_id, ad_group_id, criterion_id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    FOREIGN KEY(ad_account_id) REFERENCES ad_accounts (id) ON DELETE CASCADE
);

CREATE TABLE gads_conversion_actions (
    workspace_id UUID NOT NULL,
    ad_account_id UUID NOT NULL,
    conversion_action_id BIGINT NOT NULL,
    name TEXT,
    category VARCHAR(64),
    type VARCHAR(64),
    status VARCHAR(32),
    primary_for_goal BOOLEAN,
    synced_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (ad_account_id, conversion_action_id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    FOREIGN KEY(ad_account_id) REFERENCES ad_accounts (id) ON DELETE CASCADE
);

CREATE TABLE gads_asset_groups (
    workspace_id UUID NOT NULL,
    ad_account_id UUID NOT NULL,
    asset_group_id BIGINT NOT NULL,
    campaign_id BIGINT,
    name TEXT,
    status VARCHAR(32),
    synced_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (ad_account_id, asset_group_id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    FOREIGN KEY(ad_account_id) REFERENCES ad_accounts (id) ON DELETE CASCADE
);

CREATE TABLE gads_campaign_daily (
    workspace_id UUID NOT NULL,
    ad_account_id UUID NOT NULL,
    date DATE NOT NULL,
    campaign_id BIGINT NOT NULL,
    impressions BIGINT DEFAULT '0' NOT NULL,
    clicks BIGINT DEFAULT '0' NOT NULL,
    cost_micros BIGINT DEFAULT '0' NOT NULL,
    conversions NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    conversions_value NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    all_conversions NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    all_conversions_value NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    search_impression_share NUMERIC(7, 4),
    search_budget_lost_impression_share NUMERIC(7, 4),
    search_rank_lost_impression_share NUMERIC(7, 4),
    PRIMARY KEY (ad_account_id, date, campaign_id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    FOREIGN KEY(ad_account_id) REFERENCES ad_accounts (id) ON DELETE CASCADE
);

CREATE TABLE gads_ad_group_daily (
    workspace_id UUID NOT NULL,
    ad_account_id UUID NOT NULL,
    date DATE NOT NULL,
    ad_group_id BIGINT NOT NULL,
    campaign_id BIGINT NOT NULL,
    impressions BIGINT DEFAULT '0' NOT NULL,
    clicks BIGINT DEFAULT '0' NOT NULL,
    cost_micros BIGINT DEFAULT '0' NOT NULL,
    conversions NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    conversions_value NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    all_conversions NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    all_conversions_value NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    PRIMARY KEY (ad_account_id, date, ad_group_id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    FOREIGN KEY(ad_account_id) REFERENCES ad_accounts (id) ON DELETE CASCADE
);

CREATE TABLE gads_ad_daily (
    workspace_id UUID NOT NULL,
    ad_account_id UUID NOT NULL,
    date DATE NOT NULL,
    ad_group_id BIGINT NOT NULL,
    ad_id BIGINT NOT NULL,
    campaign_id BIGINT NOT NULL,
    impressions BIGINT DEFAULT '0' NOT NULL,
    clicks BIGINT DEFAULT '0' NOT NULL,
    cost_micros BIGINT DEFAULT '0' NOT NULL,
    conversions NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    conversions_value NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    all_conversions NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    all_conversions_value NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    PRIMARY KEY (ad_account_id, date, ad_group_id, ad_id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    FOREIGN KEY(ad_account_id) REFERENCES ad_accounts (id) ON DELETE CASCADE
);

CREATE TABLE gads_keyword_daily (
    workspace_id UUID NOT NULL,
    ad_account_id UUID NOT NULL,
    date DATE NOT NULL,
    ad_group_id BIGINT NOT NULL,
    criterion_id BIGINT NOT NULL,
    campaign_id BIGINT NOT NULL,
    impressions BIGINT DEFAULT '0' NOT NULL,
    clicks BIGINT DEFAULT '0' NOT NULL,
    cost_micros BIGINT DEFAULT '0' NOT NULL,
    conversions NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    conversions_value NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    all_conversions NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    all_conversions_value NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    PRIMARY KEY (ad_account_id, date, ad_group_id, criterion_id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    FOREIGN KEY(ad_account_id) REFERENCES ad_accounts (id) ON DELETE CASCADE
);

CREATE TABLE gads_search_term_daily (
    workspace_id UUID NOT NULL,
    ad_account_id UUID NOT NULL,
    date DATE NOT NULL,
    ad_group_id BIGINT NOT NULL,
    search_term TEXT NOT NULL,
    match_type VARCHAR(32) NOT NULL,
    campaign_id BIGINT NOT NULL,
    impressions BIGINT DEFAULT '0' NOT NULL,
    clicks BIGINT DEFAULT '0' NOT NULL,
    cost_micros BIGINT DEFAULT '0' NOT NULL,
    conversions NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    conversions_value NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    all_conversions NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    all_conversions_value NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    PRIMARY KEY (ad_account_id, date, ad_group_id, search_term, match_type),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    FOREIGN KEY(ad_account_id) REFERENCES ad_accounts (id) ON DELETE CASCADE
);

CREATE TABLE gads_campaign_segment_daily (
    workspace_id UUID NOT NULL,
    ad_account_id UUID NOT NULL,
    date DATE NOT NULL,
    campaign_id BIGINT NOT NULL,
    segment_type VARCHAR(16) NOT NULL,
    segment_value VARCHAR(64) NOT NULL,
    impressions BIGINT DEFAULT '0' NOT NULL,
    clicks BIGINT DEFAULT '0' NOT NULL,
    cost_micros BIGINT DEFAULT '0' NOT NULL,
    conversions NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    conversions_value NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    all_conversions NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    all_conversions_value NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    PRIMARY KEY (ad_account_id, date, campaign_id, segment_type, segment_value),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    FOREIGN KEY(ad_account_id) REFERENCES ad_accounts (id) ON DELETE CASCADE
);

CREATE TABLE gads_asset_group_daily (
    workspace_id UUID NOT NULL,
    ad_account_id UUID NOT NULL,
    date DATE NOT NULL,
    asset_group_id BIGINT NOT NULL,
    campaign_id BIGINT NOT NULL,
    impressions BIGINT DEFAULT '0' NOT NULL,
    clicks BIGINT DEFAULT '0' NOT NULL,
    cost_micros BIGINT DEFAULT '0' NOT NULL,
    conversions NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    conversions_value NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    all_conversions NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    all_conversions_value NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    PRIMARY KEY (ad_account_id, date, asset_group_id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    FOREIGN KEY(ad_account_id) REFERENCES ad_accounts (id) ON DELETE CASCADE
);

CREATE TABLE gads_product_daily (
    workspace_id UUID NOT NULL,
    ad_account_id UUID NOT NULL,
    date DATE NOT NULL,
    campaign_id BIGINT NOT NULL,
    product_item_id TEXT NOT NULL,
    product_title TEXT,
    product_brand TEXT,
    impressions BIGINT DEFAULT '0' NOT NULL,
    clicks BIGINT DEFAULT '0' NOT NULL,
    cost_micros BIGINT DEFAULT '0' NOT NULL,
    conversions NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    conversions_value NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    all_conversions NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    all_conversions_value NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    PRIMARY KEY (ad_account_id, date, campaign_id, product_item_id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    FOREIGN KEY(ad_account_id) REFERENCES ad_accounts (id) ON DELETE CASCADE
);

CREATE TABLE gads_campaign_monthly (
    workspace_id UUID NOT NULL,
    ad_account_id UUID NOT NULL,
    month DATE NOT NULL,
    campaign_id BIGINT NOT NULL,
    impressions BIGINT DEFAULT '0' NOT NULL,
    clicks BIGINT DEFAULT '0' NOT NULL,
    cost_micros BIGINT DEFAULT '0' NOT NULL,
    conversions NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    conversions_value NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    all_conversions NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    all_conversions_value NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    PRIMARY KEY (ad_account_id, month, campaign_id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    FOREIGN KEY(ad_account_id) REFERENCES ad_accounts (id) ON DELETE CASCADE
);

CREATE TABLE sync_jobs (
    id UUID NOT NULL,
    workspace_id UUID NOT NULL,
    ad_account_id UUID NOT NULL,
    report VARCHAR(48) NOT NULL,
    kind VARCHAR(16) NOT NULL,
    date_from DATE NOT NULL,
    date_to DATE NOT NULL,
    status VARCHAR(16) DEFAULT 'queued' NOT NULL,
    priority INTEGER DEFAULT '5' NOT NULL,
    attempts INTEGER DEFAULT '0' NOT NULL,
    run_after TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    rows INTEGER,
    last_error TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    started_at TIMESTAMP WITH TIME ZONE,
    finished_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    FOREIGN KEY(ad_account_id) REFERENCES ad_accounts (id) ON DELETE CASCADE
);

CREATE TABLE data_coverage (
    workspace_id UUID NOT NULL,
    ad_account_id UUID NOT NULL,
    report VARCHAR(48) NOT NULL,
    first_date DATE NOT NULL,
    last_date DATE NOT NULL,
    last_synced_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (ad_account_id, report),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    FOREIGN KEY(ad_account_id) REFERENCES ad_accounts (id) ON DELETE CASCADE
);

CREATE TABLE api_usage (
    day DATE NOT NULL,
    provider VARCHAR(32) NOT NULL,
    operations INTEGER DEFAULT '0' NOT NULL,
    PRIMARY KEY (day, provider)
);

CREATE TABLE sync_schedule (
    mode VARCHAR(16) NOT NULL,
    last_planned_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (mode)
);
"""

INDEXES = """
CREATE INDEX sync_jobs_queue ON sync_jobs (priority, run_after) WHERE status = 'queued';
CREATE INDEX sync_jobs_account ON sync_jobs (ad_account_id, status);
-- At most one open job per account, report and range.
CREATE UNIQUE INDEX sync_jobs_open_unique ON sync_jobs (ad_account_id, report, date_from, date_to)
  WHERE status IN ('queued', 'running');
"""


def _policies(table: str) -> str:
    # Members of the workspace read; only system sessions (the sync worker) write.
    return f"""
CREATE INDEX {table}_workspace ON {table} (workspace_id);
ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
CREATE POLICY {table}_select ON {table} FOR SELECT
  USING (app_rls_bypass() OR app_can_read_workspace(workspace_id));
CREATE POLICY {table}_write ON {table} FOR ALL
  USING (app_rls_bypass()) WITH CHECK (app_rls_bypass());
"""


def upgrade() -> None:
    op.execute(DDL)
    op.execute(INDEXES)
    for table in TENANT_TABLES:
        op.execute(_policies(table))


def downgrade() -> None:
    for table in ["sync_schedule", "api_usage", *reversed(TENANT_TABLES)]:
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
