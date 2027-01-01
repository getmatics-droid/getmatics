"""Small /.well-known answers shared by the app and mcp services."""

from __future__ import annotations

from starlette.responses import PlainTextResponse, Response

from getmatics.config import get_settings


def challenge_response() -> Response:
    """The ChatGPT plugin directory's domain verification token, as plain text.

    OpenAI fetches https://<mcp host or a parent domain>/.well-known/openai-apps-challenge
    and expects exactly the token from the submission form, nothing else.
    """
    token = get_settings().openai_apps_challenge.strip()
    if not token:
        return PlainTextResponse("Not found", status_code=404)
    return PlainTextResponse(token, headers={"Cache-Control": "no-store"})
