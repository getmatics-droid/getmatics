"""The mcp service: the ChatGPT plugin's MCP server (official MCP Python SDK).

  POST /mcp                                        Streamable HTTP (stateless, JSON)
  GET  /.well-known/oauth-protected-resource[/mcp] RFC 9728 metadata
  GET  /.well-known/openai-apps-challenge          ChatGPT directory domain check
  GET  /healthz                                    health check

Every MCP request needs a bearer token issued by the app service's OAuth server
(/oauth/token). Without one the server answers 401 with a WWW-Authenticate header
that points at the metadata, which starts the client's sign-in.

Run: uvicorn getmatics.mcp_service.main:app
"""

from __future__ import annotations

import warnings

from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy import select
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse

from getmatics import __version__
from getmatics.billing import plans
from getmatics.config import get_settings
from getmatics.db import system_session, tenant_session
from getmatics.logging_setup import configure_logging
from getmatics.mcp_service import tools
from getmatics.oauth import SCOPE
from getmatics.oauth.service import check_access_token
from getmatics.ratelimit import MCP_LIMITS, RateLimitMiddleware
from getmatics.tenancy import permissions
from getmatics.tenancy.models import Workspace
from getmatics.well_known import challenge_response

INSTRUCTIONS = """\
getmatics answers questions about the user's Google Ads and Meta Ads (Facebook and
Instagram ads) performance and, when they are connected, the Shopify store's sales,
website traffic from Google Analytics 4 and organic search from Google Search
Console, from data it has imported for one workspace. All tools are read-only.

- Money is in each account's or store's own currency. When currencies differ,
  totals are given per currency; never add them together.
- Ad tools cover both ad platforms unless you pass platform=google_ads or
  platform=meta_ads; every account and row says its platform. Google Ads and Meta
  Ads each count conversions with their own attribution, so one sale can be counted
  by both: compare conversions per platform, never add them up. Spend, clicks and
  impressions add up normally. Meta "clicks" are link clicks; Meta ad sets are
  reported as ad groups; the platform breakdown splits Meta by Facebook, Instagram
  and other placements.
- Conversions and conversion value are reported by Google or Meta (platform figures),
  not verified sales. ROAS = conversion value / spend.
- For ad platform figures use the platform terms: never call conversions "sales" or
  "orders", conversion value "revenue", cost per conversion "CAC", value per
  conversion "AOV", or ROAS "profit". A conversion may be a lead, a sign-up or a page
  view, depending on the conversion action (Meta: the events the workspace counts).
- Sales, orders, revenue, average order value, customers, ad spend per new customer
  and profit come from the Shopify store: use get_store_sales and get_top_products.
  "Total ROAS" there is store net sales / ad spend (Google Ads and Meta Ads; all
  sales, whatever brought them). Estimated profit = net sales - product cost - ad
  spend - the other costs the owner entered; always say what "profit.basis" says is
  and isn't included. If no store is connected, say so,
  then answer with the closest ad platform metric and name it correctly.
- Website traffic (sessions, users, channels, landing pages, GA4 key events) comes
  from get_website_traffic; organic Google Search clicks, impressions, queries and
  positions from get_search_performance. GA4 revenue and key events are what the
  site's tags record, not verified sales; prefer Shopify for sales.
- Dates are in each account's or store's time zone. Without dates, answers cover the
  last 30 complete days. get_account_overview gives today's date and the dates that
  have data.
- Every answer has data quality notes or warnings (for example recent days whose
  conversions may still change, history still importing, or products without a
  cost). Mention them when they affect the answer, and always say which period the
  figures cover.
"""


class DatabaseTokenVerifier:
    """Checks getmatics access tokens against the database on every request."""

    async def verify_token(self, token: str) -> AccessToken | None:
        async with system_session() as s:
            grant = await check_access_token(s, token)
        if grant is None:
            return None
        # The person's role can change after they connected: viewers, client viewers
        # and people removed from the workspace lose AI access at once.
        async with tenant_session(grant.user_id) as s:
            role = await permissions.workspace_role(s, grant.workspace_id)
            archived = await s.scalar(
                select(Workspace.archived_at).where(Workspace.id == grant.workspace_id)
            )
        # Archived workspaces refuse AI access until restored.
        if not permissions.can(role, "ai") or archived is not None:
            return None
        # ChatGPT and Claude are part of Pro. The connection works again after upgrading.
        if not (await plans.for_workspace(grant.workspace_id)).full:
            return None
        return AccessToken(
            token=token,
            client_id=grant.client_id,
            scopes=grant.scopes,
            expires_at=int(grant.expires_at.timestamp()),
            resource=grant.resource,
            subject=str(grant.user_id),
            claims={
                "iss": get_settings().oauth_issuer,
                "workspace_id": str(grant.workspace_id),
            },
        )


def protected_resource_metadata() -> dict:
    s = get_settings()
    return {
        "resource": s.mcp_resource,
        "authorization_servers": [s.oauth_issuer],
        "scopes_supported": [SCOPE],
        "bearer_methods_supported": ["header"],
        "resource_name": "getmatics",
        "resource_documentation": s.oauth_issuer + "/",
    }


def build_server() -> MCPServer:
    settings = get_settings()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        mcp = MCPServer(
            name="getmatics",
            title="getmatics",
            description="Ask about your Google Ads performance and Shopify store sales.",
            instructions=INSTRUCTIONS,
            website_url=settings.oauth_issuer,
            version=__version__,
            token_verifier=DatabaseTokenVerifier(),
            auth=AuthSettings(
                issuer_url=settings.oauth_issuer,
                resource_server_url=settings.mcp_resource,
                required_scopes=[SCOPE],
                validate_token_resource=True,
            ),
        )
    tools.register(mcp)

    @mcp.custom_route("/healthz", methods=["GET"], include_in_schema=False)
    async def healthz(request: Request) -> JSONResponse:
        return JSONResponse(
            {"status": "ok", "service": "mcp", "environment": settings.environment.value}
        )

    # ChatGPT looks for the metadata at the host root as well as under /mcp.
    @mcp.custom_route("/.well-known/oauth-protected-resource", methods=["GET"])
    async def resource_metadata(request: Request) -> JSONResponse:
        return JSONResponse(
            protected_resource_metadata(),
            headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "max-age=300"},
        )

    # ChatGPT plugin directory domain verification (plain-text token).
    @mcp.custom_route("/.well-known/openai-apps-challenge", methods=["GET"])
    async def openai_apps_challenge(request: Request):
        return challenge_response()

    return mcp


def create_app() -> Starlette:
    settings = get_settings()
    configure_logging(settings.log_level)
    mcp = build_server()
    app = mcp.streamable_http_app(
        streamable_http_path="/mcp",
        # Stateless JSON responses: any Cloud Run instance can answer any request.
        stateless_http=True,
        json_response=True,
        # Every request carries a bearer token, so DNS rebinding cannot reach data.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    app.add_middleware(RateLimitMiddleware, limits=MCP_LIMITS)
    return app


app = create_app()
