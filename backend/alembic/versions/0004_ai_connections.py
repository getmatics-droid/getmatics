"""AI connections: OAuth clients, the connections users approve (one workspace each),
authorization codes and tokens for the MCP server.

Token, code and client rows are reached only by trusted server code (the OAuth
endpoints and the MCP token check), so their policy is "system only". A user sees
and revokes their own connections through ai_connections.

Revision ID: 0004_ai_connections
Revises: 0003_sync_engine
Create Date: 2026-12-09
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004_ai_connections"
down_revision: str | None = "0003_sync_engine"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DDL = """
CREATE TABLE oauth_clients (
    client_id TEXT PRIMARY KEY,
    -- cimd: client_id is an HTTPS URL to its metadata document; dcr: registered here
    kind VARCHAR(8) NOT NULL,
    client_name TEXT,
    client_uri TEXT,
    logo_uri TEXT,
    redirect_uris JSONB NOT NULL,
    fetched_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL
);

CREATE TABLE ai_connections (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    workspace_id UUID NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    client_id TEXT NOT NULL REFERENCES oauth_clients (client_id) ON DELETE CASCADE,
    client_name TEXT NOT NULL,
    scopes TEXT NOT NULL,
    resource TEXT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    last_used_at TIMESTAMP WITH TIME ZONE,
    revoked_at TIMESTAMP WITH TIME ZONE
);
CREATE INDEX ix_ai_connections_workspace ON ai_connections (workspace_id);
CREATE INDEX ix_ai_connections_user ON ai_connections (user_id);

CREATE TABLE oauth_codes (
    code_hash BYTEA PRIMARY KEY,
    connection_id UUID NOT NULL REFERENCES ai_connections (id) ON DELETE CASCADE,
    redirect_uri TEXT NOT NULL,
    code_challenge TEXT NOT NULL,
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    used_at TIMESTAMP WITH TIME ZONE
);

CREATE TABLE oauth_tokens (
    token_hash BYTEA PRIMARY KEY,
    connection_id UUID NOT NULL REFERENCES ai_connections (id) ON DELETE CASCADE,
    kind VARCHAR(8) NOT NULL,  -- access | refresh
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    revoked_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL
);
CREATE INDEX ix_oauth_tokens_connection ON oauth_tokens (connection_id);
"""

POLICIES = """
ALTER TABLE ai_connections ENABLE ROW LEVEL SECURITY;
ALTER TABLE ai_connections FORCE ROW LEVEL SECURITY;
CREATE POLICY ai_connections_select ON ai_connections FOR SELECT
  USING (app_rls_bypass() OR user_id = app_current_user_id());
CREATE POLICY ai_connections_insert ON ai_connections FOR INSERT
  WITH CHECK (
    app_rls_bypass()
    OR (user_id = app_current_user_id() AND app_can_read_workspace(workspace_id))
  );
CREATE POLICY ai_connections_update ON ai_connections FOR UPDATE
  USING (app_rls_bypass() OR user_id = app_current_user_id());
CREATE POLICY ai_connections_delete ON ai_connections FOR DELETE
  USING (app_rls_bypass());
"""

SYSTEM_ONLY = ["oauth_clients", "oauth_codes", "oauth_tokens"]


def upgrade() -> None:
    op.execute(DDL)
    op.execute(POLICIES)
    for table in SYSTEM_ONLY:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_system_only ON {table} "
            "USING (app_rls_bypass()) WITH CHECK (app_rls_bypass())"
        )


def downgrade() -> None:
    for table in ("oauth_tokens", "oauth_codes", "ai_connections", "oauth_clients"):
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
