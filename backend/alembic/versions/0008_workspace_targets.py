"""Workspace targets: the goals insights judge campaigns against.

One row per workspace: primary objective, target ROAS, target cost per conversion
(cost per lead for lead businesses), monthly budget and the minimum conversions an
insight needs before it draws a firm conclusion. Targets are in one currency and only
apply to insights in that currency. Every member can read them; owners and admins
change them.

Revision ID: 0008_workspace_targets
Revises: 0007_audit_events
Create Date: 2026-12-10
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008_workspace_targets"
down_revision: str | None = "0007_audit_events"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE = """
CREATE TABLE workspace_targets (
    workspace_id UUID PRIMARY KEY REFERENCES workspaces (id) ON DELETE CASCADE,
    objective VARCHAR(16) DEFAULT 'not_set' NOT NULL
        CHECK (objective IN ('not_set', 'sales', 'leads', 'traffic', 'awareness')),
    currency VARCHAR(3),
    target_roas NUMERIC(10, 4) CHECK (target_roas > 0),
    target_cpa NUMERIC(14, 2) CHECK (target_cpa > 0),
    monthly_budget NUMERIC(14, 2) CHECK (monthly_budget > 0),
    min_conversions INTEGER DEFAULT 15 NOT NULL CHECK (min_conversions BETWEEN 1 AND 1000),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_by UUID REFERENCES users (id) ON DELETE SET NULL
);

ALTER TABLE workspace_targets ENABLE ROW LEVEL SECURITY;
ALTER TABLE workspace_targets FORCE ROW LEVEL SECURITY;
CREATE POLICY workspace_targets_select ON workspace_targets FOR SELECT
  USING (app_rls_bypass() OR workspace_id IN (SELECT app_readable_workspace_ids()));
CREATE POLICY workspace_targets_insert ON workspace_targets FOR INSERT
  WITH CHECK (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
CREATE POLICY workspace_targets_update ON workspace_targets FOR UPDATE
  USING (app_rls_bypass() OR app_can_manage_workspace(workspace_id))
  WITH CHECK (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
CREATE POLICY workspace_targets_delete ON workspace_targets FOR DELETE
  USING (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS workspace_targets CASCADE")
