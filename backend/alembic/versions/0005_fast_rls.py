"""Faster Row Level Security on tenant tables.

The read policies called app_can_read_workspace(workspace_id) for every row, which
looks up the workspace (itself under RLS) once per row: on a few hundred thousand
search-term rows a query took 30+ seconds instead of a fraction of one. The new
policies compare workspace_id with the list of workspaces the user can read,
computed once per query (a hashed subplan). Same rule, same
result: the list comes from the workspaces table under its own policy.

Revision ID: 0005_fast_rls
Revises: 0004_ai_connections
Create Date: 2026-12-09
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005_fast_rls"
down_revision: str | None = "0004_ai_connections"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD = "app_rls_bypass() OR app_can_read_workspace(workspace_id)"
NEW = "app_rls_bypass() OR workspace_id IN (SELECT app_readable_workspace_ids())"


def _swap(match: str, replace: str) -> str:
    # Every SELECT policy whose rule (parentheses and spaces ignored) matches `match`.
    return f"""
DO $$
DECLARE p record;
BEGIN
  FOR p IN
    SELECT schemaname, tablename, policyname FROM pg_policies
    WHERE cmd = 'SELECT'
      AND regexp_replace(qual, '[()\\s]', '', 'g') ~ {match}
  LOOP
    EXECUTE format('ALTER POLICY %I ON %I.%I USING ({replace})',
                   p.policyname, p.schemaname, p.tablename);
  END LOOP;
END $$;
"""


def upgrade() -> None:
    op.execute(
        """
-- Workspaces the current user can read (the workspaces table's own policy decides).
CREATE FUNCTION app_readable_workspace_ids() RETURNS SETOF uuid LANGUAGE sql STABLE AS $$
  SELECT w.id FROM workspaces w
$$;
"""
    )
    op.execute(_swap("'^app_rls_bypassORapp_can_read_workspaceworkspace_id$'", NEW))


def downgrade() -> None:
    op.execute(_swap("'^app_rls_bypassORworkspace_idINSELECTapp_readable_workspace_ids'", OLD))
    op.execute("DROP FUNCTION app_readable_workspace_ids()")
