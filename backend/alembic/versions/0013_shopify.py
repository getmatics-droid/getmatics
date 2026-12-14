"""Shopify stores and their synced sales data.

shopify_stores: one connected store (one per integration with provider 'shopify'),
assigned to a workspace. Holds the sync state (bulk operation in progress, the
"orders updated since" watermark, history done or not).

shop_orders, shop_order_lines, shop_refunds, shop_products, shop_variants: what the
store sold, as Shopify reports it, in the store's currency. Amounts are money, not
micros. Dates are the store's own dates (its time zone). No customer names, emails,
phone numbers or street addresses are stored: only the customer id (to tell new from
returning customers) and the country/region code.

Members of the workspace read; only system sessions (sync) write, like gads_* tables.

Revision ID: 0013_shopify
Revises: 0012_business_goals
Create Date: 2026-12-12
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0013_shopify"
down_revision: str | None = "0012_business_goals"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DATA_TABLES = ["shop_orders", "shop_order_lines", "shop_refunds", "shop_products", "shop_variants"]

UPGRADE = """
CREATE TABLE shopify_stores (
    id UUID PRIMARY KEY,
    organization_id UUID NOT NULL REFERENCES organizations (id) ON DELETE CASCADE,
    workspace_id UUID NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    integration_id UUID NOT NULL UNIQUE REFERENCES integrations (id) ON DELETE CASCADE,
    shop_domain TEXT NOT NULL,
    name TEXT,
    currency_code VARCHAR(3),
    time_zone TEXT,
    client_id TEXT NOT NULL,
    history_months INTEGER NOT NULL DEFAULT 6 CHECK (history_months BETWEEN 1 AND 48),
    history_done BOOLEAN NOT NULL DEFAULT false,
    history_from DATE,
    orders_cursor TIMESTAMP WITH TIME ZONE,
    orders_synced_at TIMESTAMP WITH TIME ZONE,
    products_synced_at TIMESTAMP WITH TIME ZONE,
    customers_count INTEGER,
    bulk_operation_id TEXT,
    bulk_kind VARCHAR(16),
    bulk_started_at TIMESTAMP WITH TIME ZONE,
    bulk_cursor TIMESTAMP WITH TIME ZONE,
    last_error TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    UNIQUE (organization_id, shop_domain)
);
CREATE INDEX ix_shopify_stores_workspace_id ON shopify_stores (workspace_id);

CREATE TABLE shop_orders (
    workspace_id UUID NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    store_id UUID NOT NULL REFERENCES shopify_stores (id) ON DELETE CASCADE,
    order_id BIGINT NOT NULL,
    name TEXT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    processed_at TIMESTAMP WITH TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
    cancelled_at TIMESTAMP WITH TIME ZONE,
    order_date DATE NOT NULL,
    test BOOLEAN NOT NULL DEFAULT false,
    financial_status VARCHAR(32),
    source_name TEXT,
    subtotal NUMERIC(16, 2) NOT NULL DEFAULT 0,
    discounts NUMERIC(16, 2) NOT NULL DEFAULT 0,
    shipping NUMERIC(16, 2) NOT NULL DEFAULT 0,
    tax NUMERIC(16, 2) NOT NULL DEFAULT 0,
    total NUMERIC(16, 2) NOT NULL DEFAULT 0,
    refunded NUMERIC(16, 2) NOT NULL DEFAULT 0,
    customer_id BIGINT,
    country_code VARCHAR(2),
    region_code VARCHAR(8),
    utm_source TEXT,
    utm_medium TEXT,
    utm_campaign TEXT,
    referrer_source TEXT,
    synced_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (store_id, order_id)
);
CREATE INDEX ix_shop_orders_workspace_date ON shop_orders (workspace_id, order_date);
CREATE INDEX ix_shop_orders_customer ON shop_orders (store_id, customer_id, processed_at);

CREATE TABLE shop_order_lines (
    workspace_id UUID NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    store_id UUID NOT NULL REFERENCES shopify_stores (id) ON DELETE CASCADE,
    line_id BIGINT NOT NULL,
    order_id BIGINT NOT NULL,
    product_id BIGINT,
    variant_id BIGINT,
    title TEXT,
    sku TEXT,
    quantity INTEGER NOT NULL DEFAULT 0,
    gross NUMERIC(16, 2) NOT NULL DEFAULT 0,
    net NUMERIC(16, 2) NOT NULL DEFAULT 0,
    PRIMARY KEY (store_id, line_id),
    FOREIGN KEY (store_id, order_id) REFERENCES shop_orders (store_id, order_id) ON DELETE CASCADE
);
CREATE INDEX ix_shop_order_lines_order ON shop_order_lines (store_id, order_id);
CREATE INDEX ix_shop_order_lines_workspace_id ON shop_order_lines (workspace_id);

CREATE TABLE shop_refunds (
    workspace_id UUID NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    store_id UUID NOT NULL REFERENCES shopify_stores (id) ON DELETE CASCADE,
    refund_id BIGINT NOT NULL,
    order_id BIGINT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    refund_date DATE NOT NULL,
    amount NUMERIC(16, 2) NOT NULL DEFAULT 0,
    PRIMARY KEY (store_id, refund_id),
    FOREIGN KEY (store_id, order_id) REFERENCES shop_orders (store_id, order_id) ON DELETE CASCADE
);
CREATE INDEX ix_shop_refunds_workspace_date ON shop_refunds (workspace_id, refund_date);

CREATE TABLE shop_products (
    workspace_id UUID NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    store_id UUID NOT NULL REFERENCES shopify_stores (id) ON DELETE CASCADE,
    product_id BIGINT NOT NULL,
    title TEXT,
    status VARCHAR(16),
    vendor TEXT,
    product_type TEXT,
    synced_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (store_id, product_id)
);
CREATE INDEX ix_shop_products_workspace_id ON shop_products (workspace_id);

CREATE TABLE shop_variants (
    workspace_id UUID NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    store_id UUID NOT NULL REFERENCES shopify_stores (id) ON DELETE CASCADE,
    variant_id BIGINT NOT NULL,
    product_id BIGINT,
    title TEXT,
    sku TEXT,
    price NUMERIC(16, 2),
    unit_cost NUMERIC(16, 2),
    synced_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (store_id, variant_id)
);
CREATE INDEX ix_shop_variants_workspace_id ON shop_variants (workspace_id);

-- Stores: readers of the workspace; organization owners and admins. Managers of the
-- workspace may change the history depth.
ALTER TABLE shopify_stores ENABLE ROW LEVEL SECURITY;
ALTER TABLE shopify_stores FORCE ROW LEVEL SECURITY;
CREATE POLICY shopify_stores_select ON shopify_stores FOR SELECT
  USING (app_rls_bypass()
         OR workspace_id IN (SELECT app_readable_workspace_ids())
         OR app_is_org_admin(organization_id));
CREATE POLICY shopify_stores_insert ON shopify_stores FOR INSERT
  WITH CHECK (app_rls_bypass());
CREATE POLICY shopify_stores_update ON shopify_stores FOR UPDATE
  USING (app_rls_bypass() OR app_can_manage_workspace(workspace_id))
  WITH CHECK (app_rls_bypass() OR app_can_manage_workspace(workspace_id));
CREATE POLICY shopify_stores_delete ON shopify_stores FOR DELETE
  USING (app_rls_bypass() OR app_is_org_admin(organization_id));
"""

DATA_POLICIES = """
ALTER TABLE {t} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {t} FORCE ROW LEVEL SECURITY;
CREATE POLICY {t}_select ON {t} FOR SELECT
  USING (app_rls_bypass() OR workspace_id IN (SELECT app_readable_workspace_ids()));
CREATE POLICY {t}_insert ON {t} FOR INSERT WITH CHECK (app_rls_bypass());
CREATE POLICY {t}_update ON {t} FOR UPDATE USING (app_rls_bypass()) WITH CHECK (app_rls_bypass());
CREATE POLICY {t}_delete ON {t} FOR DELETE USING (app_rls_bypass());
"""

DOWNGRADE = """
DROP TABLE IF EXISTS shop_variants, shop_products, shop_refunds, shop_order_lines,
  shop_orders CASCADE;
DROP TABLE IF EXISTS shopify_stores CASCADE;
DELETE FROM integrations WHERE provider = 'shopify';
"""


def upgrade() -> None:
    op.execute(UPGRADE)
    for t in DATA_TABLES:
        op.execute(DATA_POLICIES.format(t=t))


def downgrade() -> None:
    op.execute("SET LOCAL app.bypass_rls = 'on'")
    op.execute(DOWNGRADE)
