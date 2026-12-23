"""One Meta Ads connection per workspace.

Meta logins were stored per organization (like Google logins), so connecting Meta in
one workspace made it show as connected in all of them. A Meta login now belongs to
the workspace it was connected in: integrations.workspace_id. It stays NULL for Google
logins, which the organization's workspaces keep sharing.

Upgrade, for Meta logins already saved (no imported data is deleted or moved):
- A workspace that imports accounts with a login keeps it. When several workspaces do,
  each gets its own copy, credential included, so nothing has to be connected again.
- A login nobody imports with stays in the workspace it was connected from (audit log).
- A workspace that only holds history from a login it stopped using gets the login as
  "disconnected", without a credential: its history stays readable.
- Every other workspace shows Meta Ads as not connected.

Revision ID: 0017_meta_per_workspace
Revises: 0016_meta_ads
Create Date: 2026-12-23
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0017_meta_per_workspace"
down_revision: str | None = "0016_meta_ads"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# An unassigned (catalog) row per account of login {source} that login {target} lacks.
CATALOG = """
    INSERT INTO ad_accounts (id, organization_id, workspace_id, integration_id, platform,
           customer_id, login_customer_id, manager_customer_id, manager_name, name,
           currency_code, time_zone, is_manager, is_test_account, google_status, level,
           accessible, selected, history_months, history_paused)
    SELECT DISTINCT ON (a.customer_id) gen_random_uuid(), a.organization_id, NULL, {target},
           a.platform, a.customer_id, a.login_customer_id, a.manager_customer_id,
           a.manager_name, a.name, a.currency_code, a.time_zone, a.is_manager,
           a.is_test_account, a.google_status, a.level, a.accessible, false, 6, false
      FROM ad_accounts a
     WHERE a.integration_id = {source}
       AND NOT EXISTS (SELECT 1 FROM ad_accounts b
                        WHERE b.integration_id = {target} AND b.customer_id = a.customer_id)
     ORDER BY a.customer_id, a.accessible DESC;
"""

UPGRADE = f"""
ALTER TABLE integrations ADD COLUMN workspace_id UUID
  REFERENCES workspaces (id) ON DELETE CASCADE;
CREATE INDEX ix_integrations_workspace_id ON integrations (workspace_id);
DROP INDEX integrations_one_per_login;

DO $$
DECLARE login record; ws record; origin uuid; home uuid; copy uuid;
BEGIN
  FOR login IN SELECT * FROM integrations WHERE provider = 'meta_ads' LOOP
    -- Where it was connected: the audit event closest to its connection time.
    SELECT e.workspace_id INTO origin
      FROM audit_events e JOIN workspaces w ON w.id = e.workspace_id
     WHERE w.organization_id = login.organization_id AND e.action = 'meta_ads.connected'
     ORDER BY (e.actor_user_id IS NOT DISTINCT FROM login.connected_by) DESC,
              abs(extract(epoch FROM e.occurred_at - login.connected_at)) NULLS LAST
     LIMIT 1;
    -- The login itself goes to a workspace that imports with it, else to where it was
    -- connected, else to one with its history, else to the oldest workspace.
    SELECT w.id INTO home
      FROM workspaces w
      LEFT JOIN LATERAL (SELECT count(*) AS n, count(*) FILTER (WHERE a.selected) AS active
                           FROM ad_accounts a
                          WHERE a.integration_id = login.id AND a.workspace_id = w.id) u ON true
     WHERE w.organization_id = login.organization_id
     ORDER BY u.active > 0 DESC, (w.id IS NOT DISTINCT FROM origin) DESC, u.n > 0 DESC,
              w.created_at, w.id
     LIMIT 1;
    IF home IS NULL THEN  -- an organization without workspaces: nothing can use it
      DELETE FROM integrations WHERE id = login.id;
      CONTINUE;
    END IF;
    UPDATE integrations SET workspace_id = home WHERE id = login.id;

    FOR ws IN
      SELECT a.workspace_id AS id, bool_or(a.selected) AS importing
        FROM ad_accounts a
       WHERE a.integration_id = login.id
         AND a.workspace_id IS NOT NULL AND a.workspace_id <> home
       GROUP BY a.workspace_id
    LOOP
      copy := gen_random_uuid();
      INSERT INTO integrations (id, organization_id, workspace_id, provider, status,
             external_user_email, connected_by, connected_at, accounts_refreshed_at, last_error)
      VALUES (copy, login.organization_id, ws.id, login.provider,
              CASE WHEN ws.importing THEN login.status
                   ELSE 'disconnected'::integration_status END,
              login.external_user_email, login.connected_by, login.connected_at,
              login.accounts_refreshed_at,
              CASE WHEN ws.importing THEN login.last_error END);
      UPDATE ad_accounts SET integration_id = copy
       WHERE integration_id = login.id AND workspace_id = ws.id;
      IF ws.importing THEN
        INSERT INTO integration_credentials (integration_id, organization_id,
               refresh_token_encrypted, scopes, expires_at)
        SELECT copy, organization_id, refresh_token_encrypted, scopes, expires_at
          FROM integration_credentials WHERE integration_id = login.id;
        {CATALOG.format(source="login.id", target="copy")}
      END IF;
      -- The original login still reaches the accounts that just left it.
      {CATALOG.format(source="copy", target="login.id")}
    END LOOP;
  END LOOP;
END $$;

ALTER TABLE integrations ADD CONSTRAINT meta_login_has_workspace
  CHECK (provider <> 'meta_ads' OR workspace_id IS NOT NULL);
CREATE UNIQUE INDEX integrations_one_per_login
  ON integrations (organization_id, provider, lower(external_user_email))
  WHERE workspace_id IS NULL;
CREATE UNIQUE INDEX integrations_one_per_workspace_login
  ON integrations (workspace_id, provider, lower(external_user_email))
  WHERE workspace_id IS NOT NULL;

-- A workspace's own login is visible to that workspace's readers only, and managed by
-- its managers (owners and admins included).
DROP POLICY integrations_select ON integrations;
DROP POLICY integrations_insert ON integrations;
DROP POLICY integrations_update ON integrations;
CREATE POLICY integrations_select ON integrations FOR SELECT
  USING (app_rls_bypass()
         OR (workspace_id IS NULL AND app_is_org_member(organization_id))
         OR workspace_id IN (SELECT app_readable_workspace_ids()));
CREATE POLICY integrations_insert ON integrations FOR INSERT
  WITH CHECK (app_rls_bypass()
              OR (workspace_id IS NULL AND (app_is_org_admin(organization_id)
                  OR (connected_by = app_current_user_id()
                      AND app_is_org_member(organization_id))))
              OR (workspace_id IS NOT NULL AND app_can_manage_workspace(workspace_id)));
CREATE POLICY integrations_update ON integrations FOR UPDATE
  USING (app_rls_bypass()
         OR (workspace_id IS NULL AND (app_is_org_admin(organization_id)
             OR connected_by = app_current_user_id()))
         OR (workspace_id IS NOT NULL AND app_can_manage_workspace(workspace_id)));
"""

DOWNGRADE = """
ALTER TABLE integrations DROP CONSTRAINT meta_login_has_workspace;
DROP INDEX integrations_one_per_login;
DROP INDEX integrations_one_per_workspace_login;

-- Merge the copies of each login within an organization again.
CREATE TEMP TABLE gm_keep ON COMMIT DROP AS
SELECT i.id, first_value(i.id) OVER (
         PARTITION BY i.organization_id, lower(i.external_user_email)
         ORDER BY (c.integration_id IS NOT NULL) DESC, (i.status = 'connected') DESC,
                  i.connected_at DESC NULLS LAST, i.created_at, i.id
       ) AS keeper
  FROM integrations i LEFT JOIN integration_credentials c ON c.integration_id = i.id
 WHERE i.provider = 'meta_ads';
DELETE FROM ad_accounts a USING gm_keep k
 WHERE k.id = a.integration_id AND k.keeper <> k.id AND a.workspace_id IS NULL;
UPDATE ad_accounts a SET integration_id = k.keeper
  FROM gm_keep k WHERE k.id = a.integration_id AND k.keeper <> k.id;
DELETE FROM integrations i USING gm_keep k WHERE k.id = i.id AND k.keeper <> k.id;
-- Only now: without policies the forced table would hide every row above.
DROP POLICY integrations_select ON integrations;
DROP POLICY integrations_insert ON integrations;
DROP POLICY integrations_update ON integrations;
ALTER TABLE integrations DROP COLUMN workspace_id;

CREATE UNIQUE INDEX integrations_one_per_login
  ON integrations (organization_id, provider, lower(external_user_email));
CREATE POLICY integrations_select ON integrations FOR SELECT
  USING (app_rls_bypass() OR app_is_org_member(organization_id));
CREATE POLICY integrations_insert ON integrations FOR INSERT
  WITH CHECK (app_rls_bypass() OR app_is_org_admin(organization_id)
              OR (connected_by = app_current_user_id() AND app_is_org_member(organization_id)));
CREATE POLICY integrations_update ON integrations FOR UPDATE
  USING (app_rls_bypass() OR app_is_org_admin(organization_id)
         OR connected_by = app_current_user_id());
"""

# Row Level Security is forced on these tables, even for their owner: the data fixes
# must run with the system bypass, or they would touch no rows.
BYPASS = "SELECT set_config('app.bypass_rls', 'on', true)"


def upgrade() -> None:
    op.execute(BYPASS)
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(BYPASS)
    op.execute(DOWNGRADE)
