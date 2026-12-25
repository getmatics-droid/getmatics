"""AI connections: the OAuth 2.1 authorization server that lets ChatGPT (and other
MCP clients) read one workspace on a user's behalf.

- ``models``: clients, connections, codes and tokens.
- ``clients``: client lookup (Client ID Metadata Documents and dynamic registration).
- ``service``: codes, tokens, PKCE, refresh rotation, revocation, token checks.
- ``routes``: metadata, /oauth/authorize (consent), /oauth/token, /oauth/register,
  /oauth/revoke, and the portal API to list and revoke connections.
"""

SCOPE = "analytics.read"
