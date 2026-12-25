"""Organization-level Google Ads connections.

A Google login is now connected once per organization. Its ad accounts form the
organization's catalog; each workspace picks accounts from it. ``ad_accounts.
workspace_id`` is the workspace the account belongs to (NULL: not in any workspace
yet). Moving an account to another workspace moves its imported history with it.

Upgrade, for existing data:
- integrations get organization_id; per organization, connections of the same
  Google login (same email) merge into one (the one with a working credential and
  the latest connection wins). The others' credentials are deleted.
- Unselected ad account rows that never imported anything are removed; one row per
  account stays as the catalog entry (workspace NULL). Rows with imported data stay
  where they are, so nothing a workspace has imported is lost.
- An account selected in two workspaces stays selected in both. The portal asks the
  user to choose where it belongs; new selections are limited to one workspace.

Revision ID: 0011_org_connections
Revises: 0010_roles_profiles_invites
Create Date: 2026-12-10
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0011_org_connections"
down_revision: str | None = "0010_roles_profiles_invites"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE = """
-- Without policies a forced table hides every row, even from the owner: lift FORCE
-- while the policies are rebuilt (the owner then sees all rows), restore it at the end.
ALTER TABLE integrations NO FORCE ROW LEVEL SECURITY;
ALTER TABLE integration_credentials NO FORCE ROW LEVEL SECURITY;
ALTER TABLE ad_accounts NO FORCE ROW LEVEL SECURITY;
-- 1. Organization ids.
ALTER TABLE integrations ADD COLUMN organization_id UUID
  REFERENCES organizations (id) ON DELETE CASCADE;
UPDATE integrations i SET organization_id = w.organization_id
  FROM workspaces w WHERE w.id = i.workspace_id;
ALTER TABLE integrations ALTER COLUMN organization_id SET NOT NULL;
CREATE INDEX ix_integrations_organization_id ON integrations (organization_id);

ALTER TABLE ad_accounts ADD COLUMN organization_id UUID
  REFERENCES organizations (id) ON DELETE CASCADE;
UPDATE ad_accounts a SET organization_id = i.organization_id
  FROM integrations i WHERE i.id = a.integration_id;
ALTER TABLE ad_accounts ALTER COLUMN organization_id SET NOT NULL;
CREATE INDEX ix_ad_accounts_organization_id ON ad_accounts (organization_id);

ALTER TABLE integration_credentials ADD COLUMN organization_id UUID
  REFERENCES organizations (id) ON DELETE CASCADE;
UPDATE integration_credentials c SET organization_id = i.organization_id
  FROM integrations i WHERE i.id = c.integration_id;
ALTER TABLE integration_credentials ALTER COLUMN organization_id SET NOT NULL;
ALTER TABLE integration_credentials DROP COLUMN workspace_id;

-- 2. Policies that use workspace_id go before the columns change.
DROP POLICY integrations_select ON integrations;
DROP POLICY integrations_insert ON integrations;
DROP POLICY integrations_update ON integrations;
DROP POLICY integrations_delete ON integrations;
DROP POLICY ad_accounts_select ON ad_accounts;
DROP POLICY ad_accounts_insert ON ad_accounts;
DROP POLICY ad_accounts_update ON ad_accounts;
DROP POLICY ad_accounts_delete ON ad_accounts;

-- 3. Merge connections of the same Google login within an organization.
ALTER TABLE ad_accounts DROP CONSTRAINT ad_accounts_integration_id_customer_id_key;
CREATE TEMP TABLE gm_keep ON COMMIT DROP AS
SELECT i.id, first_value(i.id) OVER (
         PARTITION BY i.organization_id, i.provider,
                      coalesce(lower(i.external_user_email), i.id::text)
         ORDER BY (c.integration_id IS NOT NULL) DESC,
                  (i.status = 'connected') DESC,
                  i.connected_at DESC NULLS LAST, i.created_at
       ) AS keeper
  FROM integrations i LEFT JOIN integration_credentials c ON c.integration_id = i.id;
UPDATE ad_accounts a SET integration_id = k.keeper
  FROM gm_keep k WHERE k.id = a.integration_id AND k.keeper <> k.id;
DELETE FROM integrations i USING gm_keep k WHERE k.id = i.id AND k.keeper <> k.id;

ALTER TABLE integrations DROP CONSTRAINT integrations_workspace_id_provider_key;
ALTER TABLE integrations DROP COLUMN workspace_id;

-- 4. Catalog clean-up: unselected rows that never imported anything.
ALTER TABLE ad_accounts ALTER COLUMN workspace_id DROP NOT NULL;
CREATE TEMP TABLE gm_rows ON COMMIT DROP AS
SELECT a.id, a.integration_id, a.customer_id, a.created_at,
       (a.selected
        OR EXISTS (SELECT 1 FROM sync_jobs j WHERE j.ad_account_id = a.id)
        OR EXISTS (SELECT 1 FROM data_coverage d WHERE d.ad_account_id = a.id)) AS used
  FROM ad_accounts a;
-- A group with no used row keeps its oldest row as the catalog entry.
UPDATE ad_accounts a SET workspace_id = NULL
  FROM (SELECT DISTINCT ON (integration_id, customer_id) id
          FROM gm_rows g
         WHERE NOT EXISTS (SELECT 1 FROM gm_rows u
                            WHERE u.integration_id = g.integration_id
                              AND u.customer_id = g.customer_id AND u.used)
         ORDER BY integration_id, customer_id, created_at, id) keep
 WHERE a.id = keep.id;
DELETE FROM ad_accounts a USING gm_rows g
 WHERE g.id = a.id AND NOT g.used AND a.workspace_id IS NOT NULL;

-- One row per account and workspace, and one catalog row per account.
CREATE UNIQUE INDEX ad_accounts_in_workspace
  ON ad_accounts (integration_id, customer_id, workspace_id) WHERE workspace_id IS NOT NULL;
CREATE UNIQUE INDEX ad_accounts_unassigned
  ON ad_accounts (integration_id, customer_id) WHERE workspace_id IS NULL;
ALTER TABLE ad_accounts ADD CONSTRAINT selected_needs_workspace
  CHECK (NOT selected OR workspace_id IS NOT NULL);

CREATE UNIQUE INDEX integrations_one_per_login
  ON integrations (organization_id, provider, lower(external_user_email));

-- 5. Policies.
-- Members of the organization see its connections (the API hides the Google email
-- from client viewers). Owners and admins manage them; so does whoever connected
-- the login.
CREATE POLICY integrations_select ON integrations FOR SELECT
  USING (app_rls_bypass() OR app_is_org_member(organization_id));
CREATE POLICY integrations_insert ON integrations FOR INSERT
  WITH CHECK (app_rls_bypass() OR app_is_org_admin(organization_id)
              OR (connected_by = app_current_user_id() AND app_is_org_member(organization_id)));
CREATE POLICY integrations_update ON integrations FOR UPDATE
  USING (app_rls_bypass() OR app_is_org_admin(organization_id)
         OR connected_by = app_current_user_id());
CREATE POLICY integrations_delete ON integrations FOR DELETE
  USING (app_rls_bypass() OR app_is_org_admin(organization_id));

-- Ad accounts: readers of the workspace that holds it; owners and admins see the
-- whole catalog; whoever connected a login sees that login's accounts.
CREATE POLICY ad_accounts_select ON ad_accounts FOR SELECT
  USING (app_rls_bypass()
         OR workspace_id IN (SELECT app_readable_workspace_ids())
         OR app_is_org_admin(organization_id)
         OR integration_id IN (SELECT i.id FROM integrations i
                               WHERE i.connected_by = app_current_user_id()));
CREATE POLICY ad_accounts_insert ON ad_accounts FOR INSERT
  WITH CHECK (app_rls_bypass() OR app_is_org_admin(organization_id));
CREATE POLICY ad_accounts_update ON ad_accounts FOR UPDATE
  USING (app_rls_bypass() OR app_is_org_admin(organization_id)
         OR (workspace_id IS NOT NULL AND app_can_manage_workspace(workspace_id)))
  WITH CHECK (app_rls_bypass() OR app_is_org_admin(organization_id)
              OR (workspace_id IS NOT NULL AND app_can_manage_workspace(workspace_id)));
CREATE POLICY ad_accounts_delete ON ad_accounts FOR DELETE
  USING (app_rls_bypass() OR app_is_org_admin(organization_id));

ALTER TABLE integrations FORCE ROW LEVEL SECURITY;
ALTER TABLE integration_credentials FORCE ROW LEVEL SECURITY;
ALTER TABLE ad_accounts FORCE ROW LEVEL SECURITY;
"""

DOWNGRADE = """
-- Without policies a forced table hides every row, even from the owner: lift FORCE
-- while the policies are rebuilt (the owner then sees all rows), restore it at the end.
ALTER TABLE integrations NO FORCE ROW LEVEL SECURITY;
ALTER TABLE integration_credentials NO FORCE ROW LEVEL SECURITY;
ALTER TABLE ad_accounts NO FORCE ROW LEVEL SECURITY;
DROP POLICY integrations_select ON integrations;
DROP POLICY integrations_insert ON integrations;
DROP POLICY integrations_update ON integrations;
DROP POLICY integrations_delete ON integrations;
DROP POLICY ad_accounts_select ON ad_accounts;
DROP POLICY ad_accounts_insert ON ad_accounts;
DROP POLICY ad_accounts_update ON ad_accounts;
DROP POLICY ad_accounts_delete ON ad_accounts;
DROP INDEX integrations_one_per_login;
ALTER TABLE ad_accounts DROP CONSTRAINT selected_needs_workspace;
DROP INDEX ad_accounts_in_workspace;
DROP INDEX ad_accounts_unassigned;

-- Catalog rows have no workspace in the old model.
DELETE FROM ad_accounts WHERE workspace_id IS NULL;
ALTER TABLE ad_accounts ALTER COLUMN workspace_id SET NOT NULL;

ALTER TABLE integrations ADD COLUMN workspace_id UUID
  REFERENCES workspaces (id) ON DELETE CASCADE;
ALTER TABLE integration_credentials ADD COLUMN workspace_id UUID
  REFERENCES workspaces (id) ON DELETE CASCADE;

-- One connection per workspace again: copy each login for every workspace using it.
DO $$
DECLARE r record; target uuid; done_ws uuid[] := '{}';
BEGIN
  FOR r IN
    SELECT DISTINCT a.integration_id, a.workspace_id FROM ad_accounts a
     ORDER BY a.integration_id, a.workspace_id
  LOOP
    IF r.workspace_id = ANY(done_ws) THEN
      -- The workspace already has a connection: its accounts from this login go.
      DELETE FROM ad_accounts
       WHERE integration_id = r.integration_id AND workspace_id = r.workspace_id;
      CONTINUE;
    END IF;
    done_ws := done_ws || r.workspace_id;
    SELECT id INTO target FROM integrations
     WHERE id = r.integration_id AND workspace_id IS NULL;
    IF target IS NOT NULL THEN
      UPDATE integrations SET workspace_id = r.workspace_id WHERE id = target;
      UPDATE integration_credentials SET workspace_id = r.workspace_id
       WHERE integration_id = target;
    ELSE
      target := gen_random_uuid();
      INSERT INTO integrations (id, workspace_id, organization_id, provider, status,
             external_user_email, connected_by, connected_at, accounts_refreshed_at,
             last_error, created_at, updated_at)
      SELECT target, r.workspace_id, organization_id, provider, status,
             external_user_email, connected_by, connected_at, accounts_refreshed_at,
             last_error, created_at, updated_at
        FROM integrations WHERE id = r.integration_id;
      INSERT INTO integration_credentials (integration_id, workspace_id, organization_id,
             refresh_token_encrypted, scopes, created_at, updated_at)
      SELECT target, r.workspace_id, organization_id, refresh_token_encrypted, scopes,
             created_at, updated_at
        FROM integration_credentials WHERE integration_id = r.integration_id;
      UPDATE ad_accounts SET integration_id = target
       WHERE integration_id = r.integration_id AND workspace_id = r.workspace_id;
    END IF;
  END LOOP;
END $$;
DELETE FROM integrations WHERE workspace_id IS NULL;
ALTER TABLE integrations ALTER COLUMN workspace_id SET NOT NULL;
CREATE INDEX ix_integrations_workspace_id ON integrations (workspace_id);
ALTER TABLE integration_credentials ALTER COLUMN workspace_id SET NOT NULL;
CREATE INDEX ix_integration_credentials_workspace_id
  ON integration_credentials (workspace_id);
ALTER TABLE integrations ADD CONSTRAINT integrations_workspace_id_provider_key
  UNIQUE (workspace_id, provider);
ALTER TABLE ad_accounts ADD CONSTRAINT ad_accounts_integration_id_customer_id_key
  UNIQUE (integration_id, customer_id);

ALTER TABLE integration_credentials DROP COLUMN organization_id;
ALTER TABLE ad_accounts DROP COLUMN organization_id;
ALTER TABLE integrations DROP COLUMN organization_id;

CREATE POLICY integrations_select ON integrations FOR SELECT
  USING (app_rls_bypass() OR workspace_id IN (SELECT app_readable_workspace_ids()));
CREATE POLICY integrations_insert ON integrations FOR INSERT
  WITH CHECK (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
CREATE POLICY integrations_update ON integrations FOR UPDATE
  USING (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
CREATE POLICY integrations_delete ON integrations FOR DELETE
  USING (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
CREATE POLICY ad_accounts_select ON ad_accounts FOR SELECT
  USING (app_rls_bypass() OR workspace_id IN (SELECT app_readable_workspace_ids()));
CREATE POLICY ad_accounts_insert ON ad_accounts FOR INSERT
  WITH CHECK (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
CREATE POLICY ad_accounts_update ON ad_accounts FOR UPDATE
  USING (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
CREATE POLICY ad_accounts_delete ON ad_accounts FOR DELETE
  USING (app_rls_bypass() OR app_can_manage_workspace(workspace_id));

ALTER TABLE integrations FORCE ROW LEVEL SECURITY;
ALTER TABLE integration_credentials FORCE ROW LEVEL SECURITY;
ALTER TABLE ad_accounts FORCE ROW LEVEL SECURITY;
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
