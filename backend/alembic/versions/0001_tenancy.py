"""Tenancy tables with Row Level Security.

Revision ID: 0001_tenancy
Revises:
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0001_tenancy"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

role = postgresql.ENUM("owner", "admin", "analyst", name="member_role", create_type=False)


def _ts() -> list[sa.Column]:
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    ]


# Helper functions used by the policies. They run as the caller (SECURITY INVOKER),
# so their own queries are filtered by the same policies.
FUNCTIONS = """
CREATE FUNCTION app_current_user_id() RETURNS uuid LANGUAGE sql STABLE AS $$
  SELECT nullif(current_setting('app.user_id', true), '')::uuid
$$;

CREATE FUNCTION app_rls_bypass() RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT coalesce(current_setting('app.bypass_rls', true), '') = 'on'
$$;

CREATE FUNCTION app_is_org_member(org uuid) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT EXISTS (
    SELECT 1 FROM organization_members m
    WHERE m.organization_id = org AND m.user_id = app_current_user_id()
  )
$$;

CREATE FUNCTION app_is_org_admin(org uuid) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT EXISTS (
    SELECT 1 FROM organization_members m
    WHERE m.organization_id = org AND m.user_id = app_current_user_id()
      AND m.role IN ('owner', 'admin')
  )
$$;
"""

# Policies. FORCE makes them apply to the table owner too, which is the role the
# app connects as on Neon. users has no policies: it is identity, not tenant data,
# and the backend reaches it only by the signed-in user's own id.
POLICIES = """
ALTER TABLE organization_members ENABLE ROW LEVEL SECURITY;
ALTER TABLE organization_members FORCE ROW LEVEL SECURITY;
CREATE POLICY org_members_select ON organization_members FOR SELECT
  USING (app_rls_bypass() OR user_id = app_current_user_id());
CREATE POLICY org_members_insert ON organization_members FOR INSERT
  WITH CHECK (
    app_rls_bypass()
    OR app_is_org_admin(organization_id)
    OR (
      user_id = app_current_user_id() AND role = 'owner'
      AND EXISTS (SELECT 1 FROM organizations o
                  WHERE o.id = organization_id AND o.created_by = app_current_user_id())
    )
  );
CREATE POLICY org_members_update ON organization_members FOR UPDATE
  USING (app_rls_bypass() OR app_is_org_admin(organization_id));
CREATE POLICY org_members_delete ON organization_members FOR DELETE
  USING (app_rls_bypass() OR app_is_org_admin(organization_id));

ALTER TABLE organizations ENABLE ROW LEVEL SECURITY;
ALTER TABLE organizations FORCE ROW LEVEL SECURITY;
CREATE POLICY orgs_select ON organizations FOR SELECT
  USING (app_rls_bypass() OR created_by = app_current_user_id() OR app_is_org_member(id));
CREATE POLICY orgs_insert ON organizations FOR INSERT
  WITH CHECK (app_rls_bypass() OR created_by = app_current_user_id());
CREATE POLICY orgs_update ON organizations FOR UPDATE
  USING (app_rls_bypass() OR app_is_org_admin(id));
CREATE POLICY orgs_delete ON organizations FOR DELETE
  USING (app_rls_bypass() OR EXISTS (
    SELECT 1 FROM organization_members m
    WHERE m.organization_id = id AND m.user_id = app_current_user_id() AND m.role = 'owner'));

ALTER TABLE workspace_members ENABLE ROW LEVEL SECURITY;
ALTER TABLE workspace_members FORCE ROW LEVEL SECURITY;
CREATE POLICY ws_members_select ON workspace_members FOR SELECT
  USING (app_rls_bypass() OR user_id = app_current_user_id());
CREATE POLICY ws_members_insert ON workspace_members FOR INSERT
  WITH CHECK (app_rls_bypass() OR EXISTS (
    SELECT 1 FROM workspaces w
    WHERE w.id = workspace_id AND app_is_org_admin(w.organization_id)));
CREATE POLICY ws_members_update ON workspace_members FOR UPDATE
  USING (app_rls_bypass() OR EXISTS (
    SELECT 1 FROM workspaces w
    WHERE w.id = workspace_id AND app_is_org_admin(w.organization_id)));
CREATE POLICY ws_members_delete ON workspace_members FOR DELETE
  USING (app_rls_bypass() OR EXISTS (
    SELECT 1 FROM workspaces w
    WHERE w.id = workspace_id AND app_is_org_admin(w.organization_id)));

ALTER TABLE workspaces ENABLE ROW LEVEL SECURITY;
ALTER TABLE workspaces FORCE ROW LEVEL SECURITY;
CREATE POLICY ws_select ON workspaces FOR SELECT
  USING (
    app_rls_bypass()
    OR app_is_org_admin(organization_id)
    OR EXISTS (SELECT 1 FROM workspace_members wm
               WHERE wm.workspace_id = id AND wm.user_id = app_current_user_id())
  );
CREATE POLICY ws_insert ON workspaces FOR INSERT
  WITH CHECK (
    app_rls_bypass()
    OR (created_by = app_current_user_id() AND app_is_org_admin(organization_id))
  );
CREATE POLICY ws_update ON workspaces FOR UPDATE
  USING (app_rls_bypass() OR app_is_org_admin(organization_id));
CREATE POLICY ws_delete ON workspaces FOR DELETE
  USING (app_rls_bypass() OR app_is_org_admin(organization_id));
"""


def upgrade() -> None:
    role.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workos_user_id", sa.String(64), nullable=False, unique=True),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("first_name", sa.Text()),
        sa.Column("last_name", sa.Text()),
        sa.Column("last_login_at", sa.DateTime(timezone=True)),
        *_ts(),
    )
    op.create_table(
        "organizations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        *_ts(),
    )
    op.create_table(
        "organization_members",
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("role", role, nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_organization_members_user_id", "organization_members", ["user_id"])
    op.create_table(
        "workspaces",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        *_ts(),
    )
    op.create_index("ix_workspaces_organization_id", "workspaces", ["organization_id"])
    op.create_table(
        "workspace_members",
        sa.Column(
            "workspace_id",
            sa.Uuid(),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("role", role, nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_workspace_members_user_id", "workspace_members", ["user_id"])

    op.execute(FUNCTIONS)
    op.execute(POLICIES)


def downgrade() -> None:
    for table in ("workspace_members", "workspaces", "organization_members", "organizations"):
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
    for fn in ("app_is_org_admin", "app_is_org_member", "app_rls_bypass", "app_current_user_id"):
        op.execute(f"DROP FUNCTION IF EXISTS {fn}")
    op.drop_table("users")
    role.drop(op.get_bind(), checkfirst=True)
