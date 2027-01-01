"""Pause an account's historical import.

When set, the planner and the worker queue no backfill or monthly jobs for the
account; recent data keeps syncing. Resuming queues the next chunk again.

Revision ID: 0009_history_paused
Revises: 0008_workspace_targets
Create Date: 2026-12-10
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009_history_paused"
down_revision: str | None = "0008_workspace_targets"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE ad_accounts ADD COLUMN history_paused BOOLEAN DEFAULT false NOT NULL")


def downgrade() -> None:
    op.execute("ALTER TABLE ad_accounts DROP COLUMN history_paused")
