"""Conversions by conversion action, and conversion action settings.

Adds the settings that decide what Google's "Conversions" column counts and how it
is credited (include in conversions, counting, attribution model, lookback windows),
and a daily table of conversions per campaign and conversion action, so leads,
calls and purchases can be told apart.

Revision ID: 0006_conversion_actions
Revises: 0005_fast_rls
Create Date: 2026-12-10
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006_conversion_actions"
down_revision: str | None = "0005_fast_rls"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "gads_conversion_action_daily"

UPGRADE = f"""
ALTER TABLE gads_conversion_actions
  ADD COLUMN include_in_conversions_metric BOOLEAN,
  ADD COLUMN counting_type VARCHAR(32),
  ADD COLUMN attribution_model VARCHAR(64),
  ADD COLUMN click_through_lookback_window_days INTEGER,
  ADD COLUMN view_through_lookback_window_days INTEGER;

CREATE TABLE {TABLE} (
    workspace_id UUID NOT NULL,
    ad_account_id UUID NOT NULL,
    date DATE NOT NULL,
    campaign_id BIGINT NOT NULL,
    conversion_action_id BIGINT NOT NULL,
    conversions NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    conversions_value NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    all_conversions NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    all_conversions_value NUMERIC(20, 6) DEFAULT '0' NOT NULL,
    PRIMARY KEY (ad_account_id, date, campaign_id, conversion_action_id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    FOREIGN KEY(ad_account_id) REFERENCES ad_accounts (id) ON DELETE CASCADE
);
CREATE INDEX {TABLE}_workspace ON {TABLE} (workspace_id);
ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY;
CREATE POLICY {TABLE}_select ON {TABLE} FOR SELECT
  USING (app_rls_bypass() OR workspace_id IN (SELECT app_readable_workspace_ids()));
CREATE POLICY {TABLE}_write ON {TABLE} FOR ALL
  USING (app_rls_bypass()) WITH CHECK (app_rls_bypass());
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(f"DROP TABLE IF EXISTS {TABLE} CASCADE")
    op.execute(
        """
ALTER TABLE gads_conversion_actions
  DROP COLUMN include_in_conversions_metric,
  DROP COLUMN counting_type,
  DROP COLUMN attribution_model,
  DROP COLUMN click_through_lookback_window_days,
  DROP COLUMN view_through_lookback_window_days;
"""
    )
