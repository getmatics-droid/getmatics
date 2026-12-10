"""Account types, six roles, workspace business profile and invitations.

Roles are split by level:
- organization_members.role (org_role): owner, admin, member. Owners and admins see
  and manage every workspace; members see only the workspaces they belong to.
- workspace_members.role (workspace_role): manager, analyst, viewer, client_viewer.
  Managers change the workspace (accounts, goals, profile) and invite to it.

Existing rows: organization analyst -> member; workspace owner/admin -> manager,
workspace analyst -> analyst. Nobody loses access.

organizations.account_type: business (own business) or agency (manages clients).
Workspaces gain an optional business profile, editable later in Settings.

invitations: an email is invited to the organization (admin) or to one workspace
with a workspace role. Only a signed-in user with that verified email can accept.
Tokens are stored as SHA-256 hashes.

Revision ID: 0010_roles_profiles_invites
Revises: 0009_history_paused
Create Date: 2026-12-10
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0010_roles_profiles_invites"
down_revision: str | None = "0009_history_paused"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE = """
-- Policies that read the role column must go before its type can change.
DROP POLICY org_members_insert ON organization_members;
DROP POLICY orgs_delete ON organizations;

CREATE TYPE org_role AS ENUM ('owner', 'admin', 'member');
CREATE TYPE workspace_role AS ENUM ('manager', 'analyst', 'viewer', 'client_viewer');

ALTER TABLE organization_members ALTER COLUMN role TYPE org_role USING (
  CASE role::text WHEN 'analyst' THEN 'member' ELSE role::text END
)::org_role;
ALTER TABLE workspace_members ALTER COLUMN role TYPE workspace_role USING (
  CASE role::text WHEN 'analyst' THEN 'analyst' ELSE 'manager' END
)::workspace_role;
DROP TYPE member_role;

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
CREATE POLICY orgs_delete ON organizations FOR DELETE
  USING (app_rls_bypass() OR EXISTS (
    SELECT 1 FROM organization_members m
    WHERE m.organization_id = id AND m.user_id = app_current_user_id() AND m.role = 'owner'));

-- The caller's effective role in a workspace: owner/admin from the organization,
-- otherwise their workspace role; NULL when they cannot see it.
CREATE FUNCTION app_workspace_role(ws uuid) RETURNS text LANGUAGE sql STABLE AS $$
  SELECT coalesce(
    (SELECT m.role::text FROM workspaces w
       JOIN organization_members m ON m.organization_id = w.organization_id
      WHERE w.id = ws AND m.user_id = app_current_user_id() AND m.role IN ('owner', 'admin')),
    (SELECT wm.role::text FROM workspace_members wm
      WHERE wm.workspace_id = ws AND wm.user_id = app_current_user_id())
  )
$$;

-- Managers now manage their workspace too (connections, goals, profile, invitations).
CREATE OR REPLACE FUNCTION app_can_manage_workspace(ws uuid) RETURNS boolean
LANGUAGE sql STABLE AS $$
  SELECT EXISTS (
    SELECT 1 FROM workspaces w WHERE w.id = ws AND app_is_org_admin(w.organization_id)
  ) OR EXISTS (
    SELECT 1 FROM workspace_members wm
    WHERE wm.workspace_id = ws AND wm.user_id = app_current_user_id() AND wm.role = 'manager'
  )
$$;

ALTER TABLE organizations ADD COLUMN account_type VARCHAR(16) DEFAULT 'business' NOT NULL
  CHECK (account_type IN ('business', 'agency'));
ALTER TABLE organizations ADD COLUMN onboarded_at TIMESTAMP WITH TIME ZONE;
UPDATE organizations SET onboarded_at = created_at;

ALTER TABLE workspaces ADD COLUMN website TEXT;
ALTER TABLE workspaces ADD COLUMN industry TEXT;
ALTER TABLE workspaces ADD COLUMN business_model VARCHAR(16)
  CHECK (business_model IN ('ecommerce', 'lead_generation', 'local', 'saas', 'other'));
ALTER TABLE workspaces ADD COLUMN country VARCHAR(2);
ALTER TABLE workspaces ADD COLUMN currency VARCHAR(3);
ALTER TABLE workspaces ADD COLUMN time_zone TEXT;
ALTER TABLE workspaces ADD COLUMN archived_at TIMESTAMP WITH TIME ZONE;

DROP POLICY ws_update ON workspaces;
CREATE POLICY ws_update ON workspaces FOR UPDATE
  USING (
    app_rls_bypass()
    OR app_is_org_admin(organization_id)
    OR EXISTS (SELECT 1 FROM workspace_members wm
               WHERE wm.workspace_id = id AND wm.user_id = app_current_user_id()
                 AND wm.role = 'manager')
  );

ALTER TABLE users ADD COLUMN email_verified BOOLEAN DEFAULT false NOT NULL;

CREATE TABLE invitations (
    id UUID PRIMARY KEY,
    organization_id UUID NOT NULL REFERENCES organizations (id) ON DELETE CASCADE,
    workspace_id UUID REFERENCES workspaces (id) ON DELETE CASCADE,
    email TEXT NOT NULL,
    org_role org_role NOT NULL,
    workspace_role workspace_role,
    token_hash VARCHAR(64) NOT NULL UNIQUE,
    invited_by UUID REFERENCES users (id) ON DELETE SET NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    last_sent_at TIMESTAMP WITH TIME ZONE,
    accepted_at TIMESTAMP WITH TIME ZONE,
    accepted_by UUID REFERENCES users (id) ON DELETE SET NULL,
    revoked_at TIMESTAMP WITH TIME ZONE,
    workos_invitation_id TEXT,
    CHECK (email = lower(email)),
    CHECK (org_role <> 'owner'),
    -- An admin needs no workspace; a member always joins one workspace with a role.
    CHECK ((org_role = 'admin' AND workspace_id IS NULL AND workspace_role IS NULL)
        OR (org_role = 'member' AND workspace_id IS NOT NULL AND workspace_role IS NOT NULL))
);
CREATE INDEX ix_invitations_org ON invitations (organization_id);
CREATE INDEX ix_invitations_email ON invitations (email) WHERE accepted_at IS NULL;

-- Owners and admins see and send every invitation; managers only those to their
-- workspace, and only as workspace members. Acceptance runs in a system session
-- after the email check.
ALTER TABLE invitations ENABLE ROW LEVEL SECURITY;
ALTER TABLE invitations FORCE ROW LEVEL SECURITY;
CREATE POLICY invitations_select ON invitations FOR SELECT
  USING (app_rls_bypass() OR app_is_org_admin(organization_id)
         OR (workspace_id IS NOT NULL AND app_can_manage_workspace(workspace_id)));
CREATE POLICY invitations_insert ON invitations FOR INSERT
  WITH CHECK (app_rls_bypass() OR app_is_org_admin(organization_id)
              OR (org_role = 'member' AND workspace_id IS NOT NULL
                  AND app_can_manage_workspace(workspace_id)));
CREATE POLICY invitations_update ON invitations FOR UPDATE
  USING (app_rls_bypass() OR app_is_org_admin(organization_id)
         OR (workspace_id IS NOT NULL AND app_can_manage_workspace(workspace_id)));
"""

DOWNGRADE = """
DROP TABLE IF EXISTS invitations;
ALTER TABLE users DROP COLUMN IF EXISTS email_verified;
DROP POLICY ws_update ON workspaces;
CREATE POLICY ws_update ON workspaces FOR UPDATE
  USING (app_rls_bypass() OR app_is_org_admin(organization_id));
ALTER TABLE workspaces DROP COLUMN archived_at, DROP COLUMN time_zone, DROP COLUMN currency,
  DROP COLUMN country, DROP COLUMN business_model, DROP COLUMN industry, DROP COLUMN website;
ALTER TABLE organizations DROP COLUMN onboarded_at, DROP COLUMN account_type;
CREATE OR REPLACE FUNCTION app_can_manage_workspace(ws uuid) RETURNS boolean
LANGUAGE sql STABLE AS $$
  SELECT EXISTS (
    SELECT 1 FROM workspaces w WHERE w.id = ws AND app_is_org_admin(w.organization_id)
  )
$$;
DROP FUNCTION app_workspace_role(uuid);
DROP POLICY org_members_insert ON organization_members;
DROP POLICY orgs_delete ON organizations;
CREATE TYPE member_role AS ENUM ('owner', 'admin', 'analyst');
ALTER TABLE organization_members ALTER COLUMN role TYPE member_role USING (
  CASE role::text WHEN 'member' THEN 'analyst' ELSE role::text END
)::member_role;
ALTER TABLE workspace_members ALTER COLUMN role TYPE member_role USING (
  CASE role::text WHEN 'manager' THEN 'admin' ELSE 'analyst' END
)::member_role;
DROP TYPE workspace_role;
DROP TYPE org_role;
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
CREATE POLICY orgs_delete ON organizations FOR DELETE
  USING (app_rls_bypass() OR EXISTS (
    SELECT 1 FROM organization_members m
    WHERE m.organization_id = id AND m.user_id = app_current_user_id() AND m.role = 'owner'));
"""


# Row Level Security is forced on these tables, even for their owner: data fixes in
# this migration must run with the system bypass, or they would touch no rows.
BYPASS = "SELECT set_config('app.bypass_rls', 'on', true)"


def upgrade() -> None:
    op.execute(BYPASS)
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(BYPASS)
    op.execute(DOWNGRADE)
