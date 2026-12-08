"""The mcp service: the ChatGPT plugin's MCP server.

Milestone 5 adds the MCP tools (official MCP Python SDK, Streamable HTTP at /mcp),
OAuth protected-resource metadata and token checks. In milestone 1 it only
answers health checks, so the deployment layout (two services) is in place.
Run: uvicorn getmatics.mcp_service.main:app
"""

from __future__ import annotations

from fastapi import FastAPI

from getmatics import __version__
from getmatics.config import get_settings
from getmatics.logging_setup import configure_logging


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(title="getmatics MCP", version=__version__, docs_url=None, redoc_url=None)

    @app.get("/healthz", include_in_schema=False)
    async def healthz():
        return {"status": "ok", "service": "mcp", "environment": settings.environment.value}

    return app


app = create_app()
