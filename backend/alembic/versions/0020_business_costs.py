"""Business costs the owner enters, used to work out estimated profit.

One row per cost, currency and start date, so a new price does not change the profit of
earlier days. A NULL start date means "from the beginning". Kinds:
  payment_fee     percent of what customers paid, plus an amount per order
  shipping        average amount paid to the courier per order
  fixed_monthly   total of the fixed costs per calendar month
  average_margin  percent; used for products without a cost per item in Shopify
Every member of the workspace can read them; owners, admins and managers change them.

Revision ID: 0020_business_costs
Revises: 0017_meta_per_workspace
Create Date: 2026-12-25
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0020_business_costs"
down_revision: str | None = "0017_meta_per_workspace"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE = """
CREATE TABLE business_costs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id UUID NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    currency VARCHAR(3) NOT NULL,
    kind VARCHAR(16) NOT NULL,
    start_date DATE,
    amount NUMERIC(14, 2) CHECK (amount >= 0),
    percent NUMERIC(6, 3) CHECK (percent BETWEEN 0 AND 100),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_by UUID REFERENCES users (id) ON DELETE SET NULL,
    UNIQUE NULLS NOT DISTINCT (workspace_id, currency, kind, start_date),
    CONSTRAINT business_costs_value CHECK (
        (kind = 'payment_fee' AND (amount IS NOT NULL OR percent IS NOT NULL))
        OR (kind IN ('shipping', 'fixed_monthly') AND amount IS NOT NULL AND percent IS NULL)
        OR (kind = 'average_margin' AND percent IS NOT NULL AND amount IS NULL)
    )
);

ALTER TABLE business_costs ENABLE ROW LEVEL SECURITY;
ALTER TABLE business_costs FORCE ROW LEVEL SECURITY;
CREATE POLICY business_costs_select ON business_costs FOR SELECT
  USING (app_rls_bypass() OR workspace_id IN (SELECT app_readable_workspace_ids()));
CREATE POLICY business_costs_insert ON business_costs FOR INSERT
  WITH CHECK (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
CREATE POLICY business_costs_update ON business_costs FOR UPDATE
  USING (app_rls_bypass() OR app_can_manage_workspace(workspace_id))
  WITH CHECK (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
CREATE POLICY business_costs_delete ON business_costs FOR DELETE
  USING (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS business_costs CASCADE")
