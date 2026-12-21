"""Google Analytics 4 properties and Search Console sites, and their synced data.

web_sources: one GA4 property (kind 'ga4') or Search Console site (kind 'gsc') added
to a workspace, read through an organization's Google login (integrations row with
provider 'google_analytics' or 'search_console'). Holds the sync state: when recent
days were last refreshed and how far back the history import has got.

ga_daily, ga_channel_daily, ga_page_daily: GA4 sessions, users, key events and
revenue per day; per day and channel / source / medium; per day and landing page.
gsc_daily, gsc_query_daily, gsc_page_daily: Google Search clicks and impressions per
day; per day and query; per day and page. ``position_sum`` is position x impressions,
so average position over any period is sum(position_sum) / sum(impressions).

Members of the workspace read; only system sessions (sync) write, like gads_* tables.

Revision ID: 0015_web_sources
Revises: 0014_shopify_test_orders
Create Date: 2026-12-21
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0015_web_sources"
down_revision: str | None = "0014_shopify_test_orders"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DATA_TABLES = [
    "ga_daily",
    "ga_channel_daily",
    "ga_page_daily",
    "gsc_daily",
    "gsc_query_daily",
    "gsc_page_daily",
]

_OWNER = """
    workspace_id UUID NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    source_id UUID NOT NULL REFERENCES web_sources (id) ON DELETE CASCADE,
    day DATE NOT NULL,
"""

_GA = """
    sessions BIGINT NOT NULL DEFAULT 0,
    engaged_sessions BIGINT NOT NULL DEFAULT 0,
    new_users BIGINT NOT NULL DEFAULT 0,
    key_events NUMERIC(18, 2) NOT NULL DEFAULT 0,
    transactions BIGINT NOT NULL DEFAULT 0,
    revenue NUMERIC(18, 2) NOT NULL DEFAULT 0,
"""

_GSC = """
    clicks BIGINT NOT NULL DEFAULT 0,
    impressions BIGINT NOT NULL DEFAULT 0,
    position_sum DOUBLE PRECISION NOT NULL DEFAULT 0,
"""

UPGRADE = f"""
CREATE TABLE web_sources (
    id UUID PRIMARY KEY,
    organization_id UUID NOT NULL REFERENCES organizations (id) ON DELETE CASCADE,
    workspace_id UUID NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    integration_id UUID NOT NULL REFERENCES integrations (id) ON DELETE CASCADE,
    kind VARCHAR(8) NOT NULL CHECK (kind IN ('ga4', 'gsc')),
    external_id TEXT NOT NULL,
    name TEXT,
    account_name TEXT,
    currency_code VARCHAR(3),
    time_zone TEXT,
    history_months INTEGER NOT NULL DEFAULT 6 CHECK (history_months BETWEEN 1 AND 48),
    history_done BOOLEAN NOT NULL DEFAULT false,
    history_from DATE,
    synced_at TIMESTAMP WITH TIME ZONE,
    last_error TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    UNIQUE (workspace_id, kind, external_id)
);
CREATE INDEX ix_web_sources_workspace_id ON web_sources (workspace_id);
CREATE INDEX ix_web_sources_integration_id ON web_sources (integration_id);

CREATE TABLE ga_daily (
    {_OWNER}
    {_GA}
    total_users BIGINT NOT NULL DEFAULT 0,
    page_views BIGINT NOT NULL DEFAULT 0,
    engagement_seconds DOUBLE PRECISION NOT NULL DEFAULT 0,
    PRIMARY KEY (source_id, day)
);
CREATE INDEX ix_ga_daily_workspace_day ON ga_daily (workspace_id, day);

CREATE TABLE ga_channel_daily (
    {_OWNER}
    channel TEXT NOT NULL,
    source_medium TEXT NOT NULL,
    {_GA}
    PRIMARY KEY (source_id, day, channel, source_medium)
);
CREATE INDEX ix_ga_channel_daily_workspace_day ON ga_channel_daily (workspace_id, day);

CREATE TABLE ga_page_daily (
    {_OWNER}
    page TEXT NOT NULL,
    {_GA}
    PRIMARY KEY (source_id, day, page)
);
CREATE INDEX ix_ga_page_daily_workspace_day ON ga_page_daily (workspace_id, day);

CREATE TABLE gsc_daily (
    {_OWNER}
    {_GSC}
    PRIMARY KEY (source_id, day)
);
CREATE INDEX ix_gsc_daily_workspace_day ON gsc_daily (workspace_id, day);

CREATE TABLE gsc_query_daily (
    {_OWNER}
    query TEXT NOT NULL,
    {_GSC}
    PRIMARY KEY (source_id, day, query)
);
CREATE INDEX ix_gsc_query_daily_workspace_day ON gsc_query_daily (workspace_id, day);

CREATE TABLE gsc_page_daily (
    {_OWNER}
    page TEXT NOT NULL,
    {_GSC}
    PRIMARY KEY (source_id, day, page)
);
CREATE INDEX ix_gsc_page_daily_workspace_day ON gsc_page_daily (workspace_id, day);

-- Sources: readers of the workspace; organization owners and admins. Managers of the
-- workspace may change the history depth or remove a source (through the app, in
-- system sessions after the permission check).
ALTER TABLE web_sources ENABLE ROW LEVEL SECURITY;
ALTER TABLE web_sources FORCE ROW LEVEL SECURITY;
CREATE POLICY web_sources_select ON web_sources FOR SELECT
  USING (app_rls_bypass()
         OR workspace_id IN (SELECT app_readable_workspace_ids())
         OR app_is_org_admin(organization_id));
CREATE POLICY web_sources_insert ON web_sources FOR INSERT WITH CHECK (app_rls_bypass());
CREATE POLICY web_sources_update ON web_sources FOR UPDATE
  USING (app_rls_bypass()) WITH CHECK (app_rls_bypass());
CREATE POLICY web_sources_delete ON web_sources FOR DELETE USING (app_rls_bypass());
"""

DATA_POLICIES = """
ALTER TABLE {t} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {t} FORCE ROW LEVEL SECURITY;
CREATE POLICY {t}_select ON {t} FOR SELECT
  USING (app_rls_bypass() OR workspace_id IN (SELECT app_readable_workspace_ids()));
CREATE POLICY {t}_insert ON {t} FOR INSERT WITH CHECK (app_rls_bypass());
CREATE POLICY {t}_update ON {t} FOR UPDATE USING (app_rls_bypass()) WITH CHECK (app_rls_bypass());
CREATE POLICY {t}_delete ON {t} FOR DELETE USING (app_rls_bypass());
"""

DOWNGRADE = """
DROP TABLE IF EXISTS gsc_page_daily, gsc_query_daily, gsc_daily, ga_page_daily,
  ga_channel_daily, ga_daily CASCADE;
DROP TABLE IF EXISTS web_sources CASCADE;
DELETE FROM integrations WHERE provider IN ('google_analytics', 'search_console');
"""


def upgrade() -> None:
    op.execute(UPGRADE)
    for t in DATA_TABLES:
        op.execute(DATA_POLICIES.format(t=t))


def downgrade() -> None:
    op.execute("SET LOCAL app.bypass_rls = 'on'")
    op.execute(DOWNGRADE)
