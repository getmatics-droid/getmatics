"""Audit log: who connected, disconnected, granted or revoked access, and exported.

Append-only for users: a member can add events about their own actions in their
own organization; only owners and admins read them; nobody can change or delete
them (deleting the organization removes its log with it).

Revision ID: 0007_audit_events
Revises: 0006_conversion_actions
Create Date: 2026-12-10
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0007_audit_events"
down_revision: str | None = "0006_conversion_actions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE = """
CREATE TABLE audit_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    occurred_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    organization_id UUID NOT NULL REFERENCES organizations (id) ON DELETE CASCADE,
    workspace_id UUID REFERENCES workspaces (id) ON DELETE SET NULL,
    actor_user_id UUID REFERENCES users (id) ON DELETE SET NULL,
    action VARCHAR(64) NOT NULL,
    target TEXT,
    details JSONB
);
CREATE INDEX ix_audit_events_org_time ON audit_events (organization_id, occurred_at DESC);

ALTER TABLE audit_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_events FORCE ROW LEVEL SECURITY;
CREATE POLICY audit_events_select ON audit_events FOR SELECT
  USING (app_rls_bypass() OR app_is_org_admin(organization_id));
CREATE POLICY audit_events_insert ON audit_events FOR INSERT
  WITH CHECK (
    app_rls_bypass()
    OR (actor_user_id = app_current_user_id() AND app_is_org_member(organization_id))
  );
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS audit_events CASCADE")
