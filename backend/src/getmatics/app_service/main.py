"""The app service: portal pages and portal API. Run: uvicorn getmatics.app_service.main:app"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from getmatics import __version__
from getmatics.app_service.api import router as api_router
from getmatics.auth.routes import router as auth_router
from getmatics.auth.workos import IdentityProvider, WorkOSAuthKit
from getmatics.config import get_settings
from getmatics.db import get_engine
from getmatics.logging_setup import configure_logging


def create_app(identity_provider: IdentityProvider | None = None) -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(title="getmatics", version=__version__, docs_url="/api/docs", redoc_url=None)
    app.state.identity_provider = identity_provider or WorkOSAuthKit(settings)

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

    app.include_router(auth_router)
    app.include_router(api_router)

    portal = Path(settings.portal_dir)
    if portal.is_dir():
        app.mount("/", StaticFiles(directory=portal, html=True), name="portal")
    return app


app = create_app()
