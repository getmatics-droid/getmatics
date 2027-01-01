"""The app service: portal pages and portal API. Run: uvicorn getmatics.app_service.main:app"""

from __future__ import annotations

import logging
from html import escape
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from getmatics import __version__
from getmatics.app_service.api import router as api_router
from getmatics.ask import router as ask_router
from getmatics.auth.password import SignInLimits
from getmatics.auth.password import router as password_router
from getmatics.auth.routes import router as auth_router
from getmatics.auth.workos import IdentityProvider, WorkOSAuthKit
from getmatics.billing import routes as billing_routes
from getmatics.billing.stripe import StripeGateway
from getmatics.config import Environment, get_settings
from getmatics.db import get_engine
from getmatics.integrations import health
from getmatics.integrations.google_ads.gateway import GoogleAdsGateway, GoogleAdsRest
from getmatics.integrations.google_web import routes as google_web_routes
from getmatics.integrations.google_web.gateway import GoogleWebGateway, GoogleWebRest
from getmatics.integrations.meta_ads.gateway import MetaAdsGateway, MetaAdsRest
from getmatics.integrations.meta_ads.routes import api_router as meta_ads_api_router
from getmatics.integrations.meta_ads.routes import oauth_router as meta_ads_oauth_router
from getmatics.integrations.routes import api_router as google_ads_api_router
from getmatics.integrations.routes import oauth_router as google_ads_oauth_router
from getmatics.integrations.shopify import routes as shopify_routes
from getmatics.integrations.shopify.gateway import ShopifyGateway, ShopifyRest
from getmatics.logging_setup import configure_logging
from getmatics.metrics.client_report import router as client_report_router
from getmatics.metrics.portfolio import router as portfolio_router
from getmatics.metrics.routes import router as metrics_router
from getmatics.oauth.routes import api_router as ai_connections_router
from getmatics.oauth.routes import router as oauth_router
from getmatics.ratelimit import APP_LIMITS, RateLimitMiddleware
from getmatics.sync.routes import router as sync_router
from getmatics.tenancy.team import router as team_router
from getmatics.well_known import challenge_response

log = logging.getLogger(__name__)

# Portal pages that are public and may be served on the marketing domain
# (SITE_BASE_URL), plus the static files they load.
SITE_PAGES = ("/", "/docs/", "/privacy/", "/terms/", "/support/")
SITE_PREFIXES = ("/_next/", "/favicon")


def is_site_page(path: str) -> bool:
    return (
        path in SITE_PAGES or path.rstrip("/") + "/" in SITE_PAGES or path.startswith(SITE_PREFIXES)
    )


def create_app(
    identity_provider: IdentityProvider | None = None,
    google_ads: GoogleAdsGateway | None = None,
    shopify: ShopifyGateway | None = None,
    google_web: GoogleWebGateway | None = None,
    meta_ads: MetaAdsGateway | None = None,
) -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    # The interactive API docs are for development; production does not publish them.
    docs = None if settings.environment == Environment.PRODUCTION else "/api/docs"
    app = FastAPI(
        title="getmatics",
        version=__version__,
        docs_url=docs,
        openapi_url="/openapi.json" if docs else None,
        redoc_url=None,
    )
    app.state.identity_provider = identity_provider or WorkOSAuthKit(settings)
    app.state.sign_in_limits = SignInLimits()
    app.state.google_ads = google_ads or GoogleAdsRest(settings)
    app.state.shopify = shopify or ShopifyRest(settings)
    app.state.stripe = StripeGateway(settings)
    app.state.google_web = google_web or GoogleWebRest(settings)
    app.state.meta_ads = meta_ads or MetaAdsRest(settings)
    app.state.login_checks = {}  # when each login was last checked (integrations.health)
    if settings.google_ads_missing_settings:
        log.warning(
            "Google Ads connect is off until these settings are set",
            extra={"missing": settings.google_ads_missing_settings},
        )

    # Cookies belong to one host. If someone opens http://127.0.0.1:8000 while
    # APP_BASE_URL is http://localhost:8000, sign-in and Google connect would lose
    # their cookies on the way back. Send page visits to the configured address.
    base = urlsplit(settings.app_base_url)
    site = urlsplit(settings.site_base_url) if settings.site_base_url else None

    @app.middleware("http")
    async def canonical_host(request: Request, call_next):
        path = request.url.path
        # Behind a tunnel or proxy (VS Code dev tunnels, ngrok) the Host header can be
        # rewritten to localhost; the public host then arrives as X-Forwarded-Host.
        forwarded = request.headers.get("x-forwarded-host", "").split(",")[0].strip()
        host = forwarded or request.url.netloc
        if site is not None and host == site.netloc and is_site_page(path):
            return await call_next(request)  # public pages on the marketing domain
        if (
            request.method == "GET"
            and host != base.netloc
            and not path.startswith(("/api/", "/healthz", "/readyz", "/.well-known/"))
        ):
            query = f"?{request.url.query}" if request.url.query else ""
            return RedirectResponse(f"{base.scheme}://{base.netloc}{path}{query}", 307)
        return await call_next(request)

    # MCP clients that run in a browser (MCP Inspector) call the OAuth metadata, token,
    # registration and revocation endpoints cross-origin. No cookies are involved there.
    cors_paths = ("/.well-known/", "/oauth/token", "/oauth/register", "/oauth/revoke")

    @app.middleware("http")
    async def oauth_cors(request: Request, call_next):
        if not request.url.path.startswith(cors_paths):
            return await call_next(request)
        headers = {
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type, Authorization, MCP-Protocol-Version",
            "Access-Control-Max-Age": "600",
        }
        if request.method == "OPTIONS":
            return Response(status_code=204, headers=headers)
        response = await call_next(request)
        response.headers.update(headers)
        return response

    @app.get("/healthz", include_in_schema=False)
    async def healthz():
        return {"status": "ok", "service": "app", "environment": settings.environment.value}

    @app.get("/readyz", include_in_schema=False)
    async def readyz():
        try:
            async with get_engine().connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception:  # noqa: BLE001 - report any DB failure as not ready
            return JSONResponse({"status": "database unavailable"}, status_code=503)
        return {"status": "ok"}

    @app.get("/.well-known/openai-apps-challenge", include_in_schema=False)
    async def openai_apps_challenge():
        return challenge_response()

    app.include_router(auth_router)
    app.include_router(password_router)
    app.include_router(api_router)
    app.include_router(google_ads_oauth_router)
    app.include_router(google_ads_api_router)
    app.include_router(meta_ads_oauth_router)
    app.include_router(meta_ads_api_router)
    app.include_router(shopify_routes.oauth_router)
    app.include_router(shopify_routes.webhook_router)
    app.include_router(shopify_routes.api_router)
    app.include_router(google_web_routes.oauth_router)
    app.include_router(google_web_routes.api_router)
    app.include_router(health.router)
    app.include_router(sync_router)
    app.include_router(metrics_router)
    app.include_router(oauth_router)
    app.include_router(ai_connections_router)
    app.include_router(team_router)
    app.include_router(portfolio_router)
    app.include_router(client_report_router)
    app.include_router(ask_router)
    app.include_router(billing_routes.router)
    app.include_router(billing_routes.webhook_router)
    app.include_router(billing_routes.referral_router)

    portal = settings.portal_path
    if (portal / "index.html").is_file():
        app.mount("/", StaticFiles(directory=portal, html=True), name="portal")
    else:
        log.warning(
            "portal not found, serving a placeholder at /", extra={"portal_dir": str(portal)}
        )

        @app.get("/", include_in_schema=False)
        async def portal_missing():
            return HTMLResponse(
                "<h1>getmatics</h1><p>The portal has not been built. "
                "Run <code>npm run build</code> in <code>frontend/</code>, or set "
                f"PORTAL_DIR (currently <code>{escape(str(portal))}</code>).</p>"
                '<p><a href="/auth/google">Sign in with Google</a> still works.</p>',
                status_code=503,
            )

    app.add_middleware(RateLimitMiddleware, limits=APP_LIMITS)
    return app


app = create_app()
