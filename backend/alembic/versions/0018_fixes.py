"""Fix this week: what people did with each suggested fix.

One row per fix marked done or dismissed, with what the list said at that moment
(title, figures, the campaigns, keywords, searches or products it covers). Results are
measured from the imported reports, not stored. Each fix belongs to one ad account, so
deleting an account's imported data deletes its fixes too, and moving the account
carries them along. Members read them; owners, admins and managers change them.

Revision ID: 0018_fixes
Revises: 0017_meta_per_workspace
Create Date: 2026-12-25
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0018_fixes"
down_revision: str | None = "0017_meta_per_workspace"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE = """
CREATE TABLE workspace_fixes (
    id UUID PRIMARY KEY,
    workspace_id UUID NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    ad_account_id UUID NOT NULL REFERENCES ad_accounts (id) ON DELETE CASCADE,
    kind VARCHAR(24) NOT NULL,
    status VARCHAR(16) NOT NULL CHECK (status IN ('done', 'dismissed')),
    entities JSONB NOT NULL,
    snapshot JSONB NOT NULL,
    acted_on DATE NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    created_by UUID REFERENCES users (id) ON DELETE SET NULL
);
CREATE INDEX ix_workspace_fixes_workspace ON workspace_fixes (workspace_id, created_at DESC);
CREATE INDEX ix_workspace_fixes_ad_account ON workspace_fixes (ad_account_id);

ALTER TABLE workspace_fixes ENABLE ROW LEVEL SECURITY;
ALTER TABLE workspace_fixes FORCE ROW LEVEL SECURITY;
CREATE POLICY workspace_fixes_select ON workspace_fixes FOR SELECT
  USING (app_rls_bypass() OR workspace_id IN (SELECT app_readable_workspace_ids()));
CREATE POLICY workspace_fixes_insert ON workspace_fixes FOR INSERT
  WITH CHECK (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
CREATE POLICY workspace_fixes_update ON workspace_fixes FOR UPDATE
  USING (app_rls_bypass() OR app_can_manage_workspace(workspace_id))
  WITH CHECK (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
CREATE POLICY workspace_fixes_delete ON workspace_fixes FOR DELETE
  USING (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS workspace_fixes CASCADE")
