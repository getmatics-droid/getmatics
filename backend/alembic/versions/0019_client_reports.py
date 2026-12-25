"""Branded monthly client reports.

report_branding: the name, logo, colour and contact line an organization (usually an
agency) puts on the reports it sends to clients. One row per organization; members read
it, owners and admins change it.

report_notes: the summary and next steps written for one workspace and month. Readers of
the workspace can read them; owners, admins and managers write them.

Revision ID: 0019_client_reports
Revises: 0017_meta_per_workspace
Create Date: 2026-12-25
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0019_client_reports"
down_revision: str | None = "0017_meta_per_workspace"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE = """
CREATE TABLE report_branding (
    organization_id UUID PRIMARY KEY REFERENCES organizations (id) ON DELETE CASCADE,
    name TEXT,
    logo TEXT,
    color VARCHAR(7) CHECK (color ~ '^#[0-9a-f]{6}$'),
    contact TEXT,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_by UUID REFERENCES users (id) ON DELETE SET NULL
);
ALTER TABLE report_branding ENABLE ROW LEVEL SECURITY;
ALTER TABLE report_branding FORCE ROW LEVEL SECURITY;
CREATE POLICY report_branding_select ON report_branding FOR SELECT
  USING (app_rls_bypass() OR app_is_org_member(organization_id));
CREATE POLICY report_branding_insert ON report_branding FOR INSERT
  WITH CHECK (app_rls_bypass() OR app_is_org_admin(organization_id));
CREATE POLICY report_branding_update ON report_branding FOR UPDATE
  USING (app_rls_bypass() OR app_is_org_admin(organization_id))
  WITH CHECK (app_rls_bypass() OR app_is_org_admin(organization_id));
CREATE POLICY report_branding_delete ON report_branding FOR DELETE
  USING (app_rls_bypass() OR app_is_org_admin(organization_id));

CREATE TABLE report_notes (
    workspace_id UUID NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    month DATE NOT NULL CHECK (extract(day FROM month) = 1),
    summary TEXT,
    next_steps TEXT,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_by UUID REFERENCES users (id) ON DELETE SET NULL,
    PRIMARY KEY (workspace_id, month)
);
ALTER TABLE report_notes ENABLE ROW LEVEL SECURITY;
ALTER TABLE report_notes FORCE ROW LEVEL SECURITY;
CREATE POLICY report_notes_select ON report_notes FOR SELECT
  USING (app_rls_bypass() OR workspace_id IN (SELECT app_readable_workspace_ids()));
CREATE POLICY report_notes_insert ON report_notes FOR INSERT
  WITH CHECK (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
CREATE POLICY report_notes_update ON report_notes FOR UPDATE
  USING (app_rls_bypass() OR app_can_manage_workspace(workspace_id))
  WITH CHECK (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
CREATE POLICY report_notes_delete ON report_notes FOR DELETE
  USING (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS report_notes; DROP TABLE IF EXISTS report_branding;")
