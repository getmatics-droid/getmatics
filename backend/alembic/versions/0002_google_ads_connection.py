"""Google Ads connection: integrations, encrypted credentials, ad accounts.

Revision ID: 0002_google_ads_connection
Revises: 0001_tenancy
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0002_google_ads_connection"
down_revision: str | None = "0001_tenancy"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

status = postgresql.ENUM(
    "connected",
    "needs_reconnect",
    "error",
    "disconnected",
    name="integration_status",
    create_type=False,
)


def _ts() -> list[sa.Column]:
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    ]


def _ws_fk() -> sa.Column:
    return sa.Column(
        "workspace_id",
        sa.Uuid(),
        sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )


FUNCTIONS = """
-- Can the current user see this workspace? (Same rule as the workspaces policy.)
CREATE FUNCTION app_can_read_workspace(ws uuid) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT EXISTS (SELECT 1 FROM workspaces w WHERE w.id = ws)
$$;

-- Owners and admins of the workspace's organization manage its connections.
CREATE FUNCTION app_can_manage_workspace(ws uuid) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT EXISTS (
    SELECT 1 FROM workspaces w WHERE w.id = ws AND app_is_org_admin(w.organization_id)
  )
$$;
"""

POLICIES = """
ALTER TABLE integrations ENABLE ROW LEVEL SECURITY;
ALTER TABLE integrations FORCE ROW LEVEL SECURITY;
CREATE POLICY integrations_select ON integrations FOR SELECT
  USING (app_rls_bypass() OR app_can_read_workspace(workspace_id));
CREATE POLICY integrations_insert ON integrations FOR INSERT
  WITH CHECK (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
CREATE POLICY integrations_update ON integrations FOR UPDATE
  USING (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
CREATE POLICY integrations_delete ON integrations FOR DELETE
  USING (app_rls_bypass() OR app_can_manage_workspace(workspace_id));

-- Credentials: system sessions only. No tenant session can read or write them.
ALTER TABLE integration_credentials ENABLE ROW LEVEL SECURITY;
ALTER TABLE integration_credentials FORCE ROW LEVEL SECURITY;
CREATE POLICY credentials_system_only ON integration_credentials
  USING (app_rls_bypass()) WITH CHECK (app_rls_bypass());

ALTER TABLE ad_accounts ENABLE ROW LEVEL SECURITY;
ALTER TABLE ad_accounts FORCE ROW LEVEL SECURITY;
CREATE POLICY ad_accounts_select ON ad_accounts FOR SELECT
  USING (app_rls_bypass() OR app_can_read_workspace(workspace_id));
CREATE POLICY ad_accounts_insert ON ad_accounts FOR INSERT
  WITH CHECK (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
CREATE POLICY ad_accounts_update ON ad_accounts FOR UPDATE
  USING (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
CREATE POLICY ad_accounts_delete ON ad_accounts FOR DELETE
  USING (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
"""


def upgrade() -> None:
    status.create(op.get_bind(), checkfirst=True)
    op.create_table(
        "integrations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _ws_fk(),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("status", status, nullable=False),
        sa.Column("external_user_email", sa.Text()),
        sa.Column("connected_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("connected_at", sa.DateTime(timezone=True)),
        sa.Column("accounts_refreshed_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.Text()),
        *_ts(),
        sa.UniqueConstraint("workspace_id", "provider"),
    )
    op.create_table(
        "integration_credentials",
        sa.Column(
            "integration_id",
            sa.Uuid(),
            sa.ForeignKey("integrations.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        _ws_fk(),
        sa.Column("refresh_token_encrypted", sa.LargeBinary(), nullable=False),
        sa.Column("scopes", sa.Text(), nullable=False),
        *_ts(),
    )
    op.create_table(
        "ad_accounts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _ws_fk(),
        sa.Column(
            "integration_id",
            sa.Uuid(),
            sa.ForeignKey("integrations.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("customer_id", sa.BigInteger(), nullable=False),
        sa.Column("login_customer_id", sa.BigInteger(), nullable=False),
        sa.Column("manager_customer_id", sa.BigInteger()),
        sa.Column("name", sa.Text()),
        sa.Column("currency_code", sa.String(3)),
        sa.Column("time_zone", sa.Text()),
        sa.Column("is_manager", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_test_account", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("google_status", sa.String(32)),
        sa.Column("level", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("accessible", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("selected", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("history_months", sa.Integer(), nullable=False, server_default="6"),
        *_ts(),
        sa.UniqueConstraint("integration_id", "customer_id"),
        sa.CheckConstraint("history_months BETWEEN 1 AND 48", name="history_months_range"),
        sa.CheckConstraint("NOT (selected AND is_manager)", name="managers_not_selectable"),
    )
    op.execute(FUNCTIONS)
    op.execute(POLICIES)


def downgrade() -> None:
    op.drop_table("ad_accounts")
    op.drop_table("integration_credentials")
    op.drop_table("integrations")
    op.execute("DROP FUNCTION IF EXISTS app_can_manage_workspace(uuid)")
    op.execute("DROP FUNCTION IF EXISTS app_can_read_workspace(uuid)")
    status.drop(op.get_bind(), checkfirst=True)
