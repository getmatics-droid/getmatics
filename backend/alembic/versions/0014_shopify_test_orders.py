"""Per-store setting: count Shopify test orders in sales figures (off by default).

Revision ID: 0014_shopify_test_orders
Revises: 0013_shopify
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0014_shopify_test_orders"
down_revision: str | None = "0013_shopify"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "shopify_stores",
        sa.Column("include_test_orders", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("shopify_stores", "include_test_orders")
