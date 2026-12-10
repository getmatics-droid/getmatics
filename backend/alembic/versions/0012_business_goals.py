"""Business goals: more targets per workspace and conversion outcome mapping.

workspace_targets gains the primary outcome and the targets for leads (cost per
lead, monthly leads), sales (monthly conversions, Google-reported conversion value,
verified revenue), traffic (monthly clicks, cost per click) and growth versus the
previous month.

conversion_outcomes says what each Google Ads conversion action means for the
business (purchase, lead, call, form, sign-up, other, or ignore). Cost per lead
counts only actions mapped to lead outcomes.

Revision ID: 0012_business_goals
Revises: 0011_org_connections
Create Date: 2026-12-10
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0012_business_goals"
down_revision: str | None = "0011_org_connections"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE = """
ALTER TABLE workspace_targets
  ADD COLUMN primary_outcome VARCHAR(16)
    CHECK (primary_outcome IN ('purchase', 'lead', 'call', 'form', 'signup', 'any')),
  ADD COLUMN target_cpl NUMERIC(14, 2) CHECK (target_cpl > 0),
  ADD COLUMN monthly_leads INTEGER CHECK (monthly_leads > 0),
  ADD COLUMN monthly_conversions INTEGER CHECK (monthly_conversions > 0),
  ADD COLUMN monthly_conversion_value NUMERIC(16, 2) CHECK (monthly_conversion_value > 0),
  ADD COLUMN monthly_revenue NUMERIC(16, 2) CHECK (monthly_revenue > 0),
  ADD COLUMN growth_pct NUMERIC(7, 2) CHECK (growth_pct BETWEEN -100 AND 1000),
  ADD COLUMN monthly_clicks INTEGER CHECK (monthly_clicks > 0),
  ADD COLUMN target_cpc NUMERIC(12, 2) CHECK (target_cpc > 0);

CREATE TABLE conversion_outcomes (
    workspace_id UUID NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    ad_account_id UUID NOT NULL REFERENCES ad_accounts (id) ON DELETE CASCADE,
    conversion_action_id BIGINT NOT NULL,
    outcome VARCHAR(16) NOT NULL
        CHECK (outcome IN ('purchase', 'lead', 'call', 'form', 'signup', 'other', 'ignore')),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_by UUID REFERENCES users (id) ON DELETE SET NULL,
    PRIMARY KEY (ad_account_id, conversion_action_id)
);
CREATE INDEX ix_conversion_outcomes_workspace_id ON conversion_outcomes (workspace_id);

ALTER TABLE conversion_outcomes ENABLE ROW LEVEL SECURITY;
ALTER TABLE conversion_outcomes FORCE ROW LEVEL SECURITY;
CREATE POLICY conversion_outcomes_select ON conversion_outcomes FOR SELECT
  USING (app_rls_bypass() OR workspace_id IN (SELECT app_readable_workspace_ids()));
CREATE POLICY conversion_outcomes_insert ON conversion_outcomes FOR INSERT
  WITH CHECK (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
CREATE POLICY conversion_outcomes_update ON conversion_outcomes FOR UPDATE
  USING (app_rls_bypass() OR app_can_manage_workspace(workspace_id))
  WITH CHECK (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
CREATE POLICY conversion_outcomes_delete ON conversion_outcomes FOR DELETE
  USING (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
"""

DOWNGRADE = """
DROP TABLE IF EXISTS conversion_outcomes CASCADE;
ALTER TABLE workspace_targets
  DROP COLUMN primary_outcome,
  DROP COLUMN target_cpl,
  DROP COLUMN monthly_leads,
  DROP COLUMN monthly_conversions,
  DROP COLUMN monthly_conversion_value,
  DROP COLUMN monthly_revenue,
  DROP COLUMN growth_pct,
  DROP COLUMN monthly_clicks,
  DROP COLUMN target_cpc;
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)
