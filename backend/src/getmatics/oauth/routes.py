"""OAuth 2.1 authorization server for AI connections, plus the portal API for them.

  GET  /.well-known/oauth-authorization-server   RFC 8414 metadata
  GET  /oauth/authorize                          consent page (pick a workspace)
  POST /oauth/authorize                          the user's decision
  POST /oauth/token                              authorization_code, refresh_token
  POST /oauth/register                           RFC 7591 dynamic registration
  POST /oauth/revoke                             RFC 7009
  GET  /api/workspaces/{id}/ai-connections       the signed-in user's connections
  DELETE /api/ai-connections/{id}                revoke one

Every authorization response carries ``iss`` (RFC 9207), so ChatGPT can use its
stable redirect URI.
"""

from __future__ import annotations

import base64
import logging
import uuid
from datetime import datetime
from html import escape
from typing import Annotated, Any
from urllib.parse import unquote, urlencode, urlsplit

from fastapi import APIRouter, Cookie, Depends, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select

from getmatics import audit
from getmatics.auth import tokens
from getmatics.auth.routes import current_user_id, session_user_id
from getmatics.billing import plans
from getmatics.config import get_settings
from getmatics.db import system_session, tenant_session
from getmatics.oauth import SCOPE, clients, service
from getmatics.oauth.models import AiConnection, OAuthClient
from getmatics.tenancy import permissions
from getmatics.tenancy import service as tenancy

log = logging.getLogger(__name__)

router = APIRouter(tags=["oauth"])
api_router = APIRouter(prefix="/api", tags=["ai-connections"])

CONSENT_MAX_AGE = 600
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


def authorization_server_metadata() -> dict[str, Any]:
    s = get_settings()
    issuer = s.oauth_issuer
    return {
        "issuer": issuer,
        "authorization_endpoint": f"{issuer}/oauth/authorize",
        "token_endpoint": f"{issuer}/oauth/token",
        "registration_endpoint": f"{issuer}/oauth/register",
        "revocation_endpoint": f"{issuer}/oauth/revoke",
        "scopes_supported": [SCOPE],
        "response_types_supported": ["code"],
        "response_modes_supported": ["query"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "revocation_endpoint_auth_methods_supported": ["none"],
        "client_id_metadata_document_supported": True,
        "authorization_response_iss_parameter_supported": True,
        "service_documentation": f"{issuer}/",
    }


@router.get("/.well-known/oauth-authorization-server", include_in_schema=False)
async def metadata() -> JSONResponse:
    return JSONResponse(authorization_server_metadata(), headers={"Cache-Control": "max-age=300"})


# Some clients look for the metadata under the issuer path variant too.
router.add_api_route(
    "/.well-known/oauth-authorization-server/{rest:path}", metadata, include_in_schema=False
)


# --- authorize -------------------------------------------------------------------


def _page(title: str, body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(
        f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)} · getmatics</title>
<style>
:root{{--ink:#14161a;--muted:#5d6370;--line:#e4e6eb;--accent:#14765a;--soft:#f5f6f8}}
*{{box-sizing:border-box}}
body{{margin:0;font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;color:var(--ink);
background:var(--soft);display:flex;min-height:100vh;align-items:center;justify-content:center;padding:24px}}
main{{background:#fff;border:1px solid var(--line);border-radius:16px;max-width:460px;width:100%;
padding:28px;box-shadow:0 8px 30px rgba(20,22,26,.06)}}
h1{{font-size:20px;margin:0 0 6px}} p{{margin:0 0 14px}} .muted{{color:var(--muted);font-size:13px}}
.brand{{font-weight:700;letter-spacing:-.01em;margin-bottom:18px;color:var(--accent)}}
ul{{padding-left:18px;margin:0 0 16px}} li{{margin:4px 0}}
label.ws{{display:flex;gap:10px;align-items:center;border:1px solid var(--line);border-radius:10px;
padding:10px 12px;margin:0 0 8px;cursor:pointer}}
label.ws:has(input:checked){{border-color:var(--accent);background:#eef7f3}}
.row{{display:flex;gap:10px;margin-top:18px}}
button{{flex:1;font:inherit;font-weight:600;border-radius:10px;padding:10px 14px;cursor:pointer;
border:1px solid var(--line);background:#fff;color:var(--ink)}}
button.primary{{background:var(--accent);border-color:var(--accent);color:#fff}}
a{{color:var(--accent)}}
</style></head><body><main><div class="brand">getmatics</div>{body}</main></body></html>""",
        status_code=status,
        headers={
            **NO_STORE,
            # The consent page must never be framed (clickjacking).
            "X-Frame-Options": "DENY",
            "Content-Security-Policy": "frame-ancestors 'none'",
        },
    )


def _error_page(message: str) -> HTMLResponse:
    return _page(
        "Cannot connect",
        f"<h1>This app cannot connect</h1><p>{escape(message)}</p>"
        '<p class="muted">Go back to the app and try connecting again. If it keeps happening, '
        "the app's sign-in settings are wrong.</p>",
        400,
    )


def _redirect_with(redirect_uri: str, **params: str | None) -> RedirectResponse:
    query = urlencode({k: v for k, v in params.items() if v is not None})
    sep = "&" if urlsplit(redirect_uri).query else "?"
    return RedirectResponse(f"{redirect_uri}{sep}{query}", status_code=303, headers=NO_STORE)


def _error_redirect(redirect_uri: str, state: str | None, error: str, description: str):
    return _redirect_with(
        redirect_uri,
        error=error,
        error_description=description,
        state=state,
        iss=get_settings().oauth_issuer,
    )


async def _load_client(client_id: str | None) -> OAuthClient | str:
    """The client, or a message explaining why it cannot be used."""
    if not client_id:
        return "The request did not say which app is asking (client_id is missing)."
    try:
        async with system_session() as s:
            client = await clients.get_client(s, client_id, fetch=clients.fetch_metadata_document)
    except clients.ClientError as exc:
        log.warning("oauth client rejected", extra={"client_id": client_id, "reason": str(exc)})
        return f"The app's registration could not be used: {exc}."
    return client or "This app is not registered (unknown client_id)."


@router.get("/oauth/authorize", include_in_schema=False)
async def authorize(
    request: Request,
    client_id: str | None = None,
    redirect_uri: str | None = None,
    response_type: str | None = None,
    state: str | None = None,
    code_challenge: str | None = None,
    code_challenge_method: str | None = None,
    resource: str | None = None,
    scope: str | None = None,
    gm_session: Annotated[str | None, Cookie()] = None,
):
    client = await _load_client(client_id)
    if isinstance(client, str):
        return _error_page(client)
    if redirect_uri is None and len(client.redirect_uris) == 1:
        redirect_uri = client.redirect_uris[0]
    if not clients.redirect_uri_registered(redirect_uri, client.redirect_uris):
        # Never redirect to an address the app did not register.
        return _error_page("The app sent a redirect address it has not registered.")
    if response_type != "code":
        return _error_redirect(
            redirect_uri, state, "unsupported_response_type", "Only response_type=code."
        )
    if not code_challenge or code_challenge_method != "S256":
        return _error_redirect(
            redirect_uri, state, "invalid_request", "PKCE with S256 is required."
        )
    if service.canonical_resource(resource) is None:
        return _error_redirect(
            redirect_uri, state, "invalid_target", "Unknown resource for this server."
        )

    user_id = session_user_id(gm_session)
    if user_id is None:
        target = request.url.path + "?" + request.url.query
        return RedirectResponse("/auth/login?" + urlencode({"next": target}), status_code=302)

    async with tenant_session(user_id) as s:
        orgs = await tenancy.list_organizations(s, user_id)
    # Only workspaces where the person's role allows AI access (not viewers).
    workspaces = [
        (o.name, w)
        for o in orgs
        for w in o.workspaces
        if permissions.can(o.workspace_roles.get(w.id), "ai")
    ]
    app_name = escape(client.client_name or "An app")
    allowed = await plans.for_workspaces([w.id for _, w in workspaces])
    if workspaces and not any(allowed.get(w.id, plans.OFF).full for _, w in workspaces):
        return _page(
            "AI connections are not included",
            f"<h1>{app_name} cannot connect yet</h1><p>AI connections are not included in the "
            "plan of your getmatics workspace.</p>"
            f'<p><a href="{escape(get_settings().oauth_issuer)}/app/">Open getmatics</a></p>',
        )
    workspaces = [(o, w) for o, w in workspaces if allowed.get(w.id, plans.OFF).full]
    if not workspaces:
        return _page(
            "Set up getmatics first",
            f"<h1>Set up getmatics first</h1><p>{app_name} wants to read your marketing data, "
            "but you have no workspace yet.</p>"
            f'<p><a href="{escape(get_settings().oauth_issuer)}/app/">Open getmatics</a> to '
            "create one and connect Google Ads, then connect again.</p>",
        )

    request_token = tokens.sign(
        {
            "uid": str(user_id),
            "cid": client.client_id,
            "ru": redirect_uri,
            "cc": code_challenge,
            "st": state,
        },
        CONSENT_MAX_AGE,
        "oauth_consent",
    )
    choices = "".join(
        f'<label class="ws"><input type="radio" name="workspace_id" value="{w.id}"'
        f"{' checked' if i == 0 else ''} required>"
        f"<span><strong>{escape(w.name)}</strong><br>"
        f'<span class="muted">{escape(org)}</span></span></label>'
        for i, (org, w) in enumerate(workspaces)
    )
    host = escape(urlsplit(redirect_uri).hostname or "")
    return _page(
        f"Connect {client.client_name or 'app'}",
        f"""<h1>Allow {app_name} to read your data?</h1>
<p class="muted">Returning to {host}</p>
<p>{app_name} will be able to:</p>
<ul><li>Read performance figures, campaigns, ads, keywords and search terms in the
workspace you choose</li><li>See your ad account names and currencies</li></ul>
<p>It cannot change anything in getmatics or Google Ads. Remove access at any time under
<strong>AI connections</strong> in getmatics.</p>
<form method="post" action="/oauth/authorize">
<input type="hidden" name="request" value="{escape(request_token)}">
<p><strong>Workspace</strong></p>{choices}
<div class="row"><button type="submit" name="decision" value="deny">Cancel</button>
<button class="primary" type="submit" name="decision" value="allow">Allow</button></div>
</form>
<p class="muted" style="margin-top:16px"><a href="/privacy/" target="_blank">Privacy Policy</a>
 · <a href="/terms/" target="_blank">Terms</a></p>""",
    )


@router.post("/oauth/authorize", include_in_schema=False)
async def decide(
    request_token: Annotated[str, Form(alias="request")],
    decision: Annotated[str, Form()],
    workspace_id: Annotated[uuid.UUID | None, Form()] = None,
    gm_session: Annotated[str | None, Cookie()] = None,
):
    req = tokens.verify(request_token, "oauth_consent")
    user_id = session_user_id(gm_session)
    if req is None or user_id is None or req["uid"] != str(user_id):
        return _error_page("This consent page expired. Start connecting again from the app.")
    redirect_uri, state = req["ru"], req.get("st")
    if decision != "allow":
        return _error_redirect(redirect_uri, state, "access_denied", "The user cancelled.")
    if workspace_id is None:
        return _error_page("Choose a workspace.")
    try:
        async with tenant_session(user_id) as s:
            await tenancy.get_workspace(s, workspace_id)  # Row Level Security decides
            role = await permissions.workspace_role(s, workspace_id)
    except tenancy.NotFound:
        return _error_page("You do not have access to that workspace.")
    if not permissions.can(role, "ai"):
        return _error_page("Your role in that workspace does not include AI access.")
    if not (await plans.for_workspace(workspace_id)).full:
        return _error_page("That workspace's plan does not include AI connections.")
    async with system_session() as s:
        client = await s.get(OAuthClient, req["cid"])
        if client is None or not clients.redirect_uri_registered(
            redirect_uri, client.redirect_uris
        ):
            return _error_page("This app's registration changed. Start connecting again.")
        code = await service.approve(
            s,
            user_id=user_id,
            workspace_id=workspace_id,
            client=client,
            redirect_uri=redirect_uri,
            code_challenge=req["cc"],
        )
        await audit.record(
            s,
            "ai_connection.granted",
            actor=user_id,
            workspace_id=workspace_id,
            target=client.client_name,
        )
    log.info(
        "ai connection approved",
        extra={"user_id": str(user_id), "workspace_id": str(workspace_id), "client": client.kind},
    )
    return _redirect_with(redirect_uri, code=code, state=state, iss=get_settings().oauth_issuer)


# --- token, register, revoke ---------------------------------------------------------


def _token_error(error: str, description: str, status: int = 400) -> JSONResponse:
    return JSONResponse(
        {"error": error, "error_description": description}, status_code=status, headers=NO_STORE
    )


def _basic_client_id(request: Request) -> str | None:
    """client_id from HTTP Basic auth (client_secret_basic clients send it there)."""
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("basic "):
        return None
    try:
        decoded = base64.b64decode(header[6:]).decode()
    except ValueError:
        return None
    return unquote(decoded.split(":", 1)[0]) or None


@router.post("/oauth/token", include_in_schema=False)
async def token(request: Request):
    form = await request.form()
    grant_type = form.get("grant_type")
    client_id = form.get("client_id") or _basic_client_id(request)
    if not isinstance(client_id, str) or not client_id:
        return _token_error("invalid_client", "client_id is required.", 401)
    result: service.TokenPair | service.GrantError
    async with system_session() as s:
        try:
            if grant_type == "authorization_code":
                result = await service.exchange_code(
                    s,
                    client_id=client_id,
                    code=str(form.get("code") or ""),
                    redirect_uri=form.get("redirect_uri"),  # type: ignore[arg-type]
                    code_verifier=form.get("code_verifier"),  # type: ignore[arg-type]
                    resource=form.get("resource"),  # type: ignore[arg-type]
                )
            elif grant_type == "refresh_token":
                result = await service.refresh(
                    s,
                    client_id=client_id,
                    refresh_token=str(form.get("refresh_token") or ""),
                    resource=form.get("resource"),  # type: ignore[arg-type]
                )
            else:
                result = service.GrantError(
                    "unsupported_grant_type", "Use authorization_code or refresh_token."
                )
        except service.GrantError as exc:
            # Keep what the attempt recorded (a used code, revoked tokens).
            result = exc
    if isinstance(result, service.GrantError):
        return _token_error(result.error, result.description)
    return JSONResponse(result.as_response(), headers=NO_STORE)


@router.post("/oauth/register", include_in_schema=False)
async def register(request: Request):
    try:
        meta = await request.json()
    except ValueError:
        meta = None
    if not isinstance(meta, dict):
        return _token_error("invalid_client_metadata", "Send client metadata as a JSON object.")
    try:
        async with system_session() as s:
            client = await clients.register_client(s, meta)
    except clients.ClientError as exc:
        error = "invalid_redirect_uri" if "redirect" in str(exc) else "invalid_client_metadata"
        return _token_error(error, str(exc))
    log.info("oauth client registered", extra={"client_name": client.client_name})
    return JSONResponse(
        {
            "client_id": client.client_id,
            "client_id_issued_at": int(client.created_at.timestamp()),
            "client_name": client.client_name,
            "redirect_uris": client.redirect_uris,
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
            "scope": SCOPE,
        },
        status_code=201,
        headers=NO_STORE,
    )


@router.post("/oauth/revoke", include_in_schema=False)
async def revoke(request: Request):
    form = await request.form()
    value = form.get("token")
    if isinstance(value, str) and value:
        async with system_session() as s:
            await service.revoke_token(s, value)
    return Response(status_code=200, headers=NO_STORE)


# --- portal API ----------------------------------------------------------------------

UserId = Annotated[uuid.UUID, Depends(current_user_id)]


class ConnectionOut(BaseModel):
    id: uuid.UUID
    app_name: str
    client_host: str | None
    scopes: list[str]
    created_at: datetime
    last_used_at: datetime | None


class ConnectionsOut(BaseModel):
    mcp_url: str
    connections: list[ConnectionOut]


def _host(client_id: str) -> str | None:
    return urlsplit(client_id).hostname if clients.is_cimd_client_id(client_id) else None


@api_router.get("/workspaces/{workspace_id}/ai-connections", response_model=ConnectionsOut)
async def list_connections(workspace_id: uuid.UUID, user_id: UserId) -> ConnectionsOut:
    try:
        async with tenant_session(user_id) as s:
            await tenancy.get_workspace(s, workspace_id)
            rows = (
                await s.scalars(
                    select(AiConnection)
                    .where(
                        AiConnection.workspace_id == workspace_id,
                        AiConnection.user_id == user_id,
                        AiConnection.revoked_at.is_(None),
                    )
                    .order_by(AiConnection.created_at.desc())
                )
            ).all()
    except tenancy.NotFound as exc:
        raise HTTPException(404, "Workspace not found") from exc
    return ConnectionsOut(
        mcp_url=get_settings().mcp_resource,
        connections=[
            ConnectionOut(
                id=c.id,
                app_name=c.client_name,
                client_host=_host(c.client_id),
                scopes=c.scopes.split(),
                created_at=c.created_at,
                last_used_at=c.last_used_at,
            )
            for c in rows
        ],
    )


@api_router.delete("/ai-connections/{connection_id}", status_code=204)
async def delete_connection(connection_id: uuid.UUID, user_id: UserId) -> Response:
    async with tenant_session(user_id) as s:
        connection = await s.get(AiConnection, connection_id)  # only the user's own
    if connection is None:
        raise HTTPException(404, "Connection not found")
    async with system_session() as s:
        await service.revoke_connection(s, connection_id)
        await audit.record(
            s,
            "ai_connection.revoked",
            actor=user_id,
            workspace_id=connection.workspace_id,
            target=connection.client_name,
        )
    log.info("ai connection revoked", extra={"user_id": str(user_id)})
    return Response(status_code=204)
