"""OAuth clients: who is asking for access.

Two ways a client identifies itself:

- Client ID Metadata Document (CIMD, preferred by ChatGPT): the client_id is an
  HTTPS URL, e.g. https://chatgpt.com/oauth/client.json, serving JSON with the
  client's name and redirect URIs. We fetch it, check it and cache it for a day.
- Dynamic Client Registration (RFC 7591): the client POSTs its metadata to
  /oauth/register once and gets a random client_id back (MCP Inspector, others).

Every client is treated as public: PKCE protects the code, and any client
authentication a client sends (secret or signed assertion) is not needed.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import secrets
import socket
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import httpx
from sqlalchemy import delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.config import get_settings
from getmatics.oauth.models import AiConnection, OAuthClient

CIMD_CACHE = timedelta(hours=24)
CIMD_MAX_BYTES = 10_000
MAX_REDIRECT_URIS = 10
MAX_URI_LENGTH = 2000

Fetcher = Callable[[str], Awaitable[dict[str, Any]]]


class ClientError(ValueError):
    """The client's metadata is unusable; the message is safe to show."""


def is_cimd_client_id(client_id: str) -> bool:
    return client_id.startswith("https://")


def valid_redirect_uri(uri: str) -> bool:
    """HTTPS anywhere, or plain HTTP on this computer (native and dev tools)."""
    if not isinstance(uri, str) or len(uri) > MAX_URI_LENGTH or "#" in uri:
        return False
    parts = urlsplit(uri)
    if parts.scheme == "https" and parts.hostname:
        return True
    return parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1", "::1")


LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "::1")


def _without_port(uri: str) -> tuple[str, str | None, str, str]:
    parts = urlsplit(uri)
    return parts.scheme, parts.hostname, parts.path, parts.query


def redirect_uri_registered(uri: str | None, registered: list[str]) -> bool:
    """Exact match, or, for an HTTP loopback address, a match that ignores the port.

    Native apps (Claude Code, for example) listen on a different port each time and
    register ``http://localhost/callback`` without one (RFC 8252 section 7.3).
    """
    if not uri:
        return False
    if uri in registered:
        return True
    try:
        wanted = _without_port(uri)
        if wanted[0] != "http" or wanted[1] not in LOOPBACK_HOSTS:
            return False
        return any(_without_port(r) == wanted for r in registered)
    except ValueError:
        return False


def _check_redirect_uris(value: Any) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ClientError("redirect_uris must be a non-empty list")
    if len(value) > MAX_REDIRECT_URIS:
        raise ClientError("too many redirect_uris")
    bad = [u for u in value if not valid_redirect_uri(u)]
    if bad:
        raise ClientError("redirect_uris must be HTTPS, or HTTP on localhost")
    return list(value)


def _text(meta: dict[str, Any], key: str, limit: int = 200) -> str | None:
    value = meta.get(key)
    return value.strip()[:limit] if isinstance(value, str) and value.strip() else None


def _https(meta: dict[str, Any], key: str) -> str | None:
    value = _text(meta, key, MAX_URI_LENGTH)
    return value if value and value.startswith("https://") else None


async def _public_host(host: str) -> None:
    if get_settings().oauth_cimd_allow_private_hosts:
        return
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ClientError("client_id host cannot be resolved") from exc
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if not address.is_global:
            raise ClientError("client_id host is not a public address")


async def fetch_metadata_document(url: str) -> dict[str, Any]:
    """GET a client's metadata document: public HTTPS host, no redirects, small JSON."""
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.path in ("", "/"):
        raise ClientError("client_id must be an HTTPS URL with a path")
    if parts.fragment or parts.username or parts.password:
        raise ClientError("client_id must not contain a fragment or credentials")
    await _public_host(parts.hostname)
    try:
        async with httpx.AsyncClient(timeout=5, follow_redirects=False) as http:
            async with http.stream("GET", url, headers={"Accept": "application/json"}) as r:
                if r.status_code != 200:
                    raise ClientError(f"client metadata document returned HTTP {r.status_code}")
                body = b""
                async for chunk in r.aiter_bytes():
                    body += chunk
                    if len(body) > CIMD_MAX_BYTES:
                        raise ClientError("client metadata document is too large")
    except httpx.HTTPError as exc:
        raise ClientError("client metadata document could not be fetched") from exc
    try:
        doc = json.loads(body)
    except ValueError as exc:
        raise ClientError("client metadata document is not JSON") from exc
    if not isinstance(doc, dict):
        raise ClientError("client metadata document is not a JSON object")
    return doc


def _from_metadata_document(client_id: str, doc: dict[str, Any]) -> dict[str, Any]:
    if doc.get("client_id") != client_id:
        raise ClientError("client metadata document has a different client_id")
    if "client_secret" in doc:
        raise ClientError("client metadata document must not contain a secret")
    # ChatGPT's document declares private_key_jwt. We advertise only "none", so the
    # client uses PKCE without client authentication (the intersection of methods).
    method = doc.get("token_endpoint_auth_method", "none")
    if method.startswith("client_secret"):
        raise ClientError("a metadata document cannot use a client secret")
    return {
        "client_name": _text(doc, "client_name") or urlsplit(client_id).hostname,
        "client_uri": _https(doc, "client_uri"),
        "logo_uri": _https(doc, "logo_uri"),
        "redirect_uris": _check_redirect_uris(doc.get("redirect_uris")),
    }


async def get_client(
    session: AsyncSession, client_id: str, fetch: Fetcher = fetch_metadata_document
) -> OAuthClient | None:
    """The client, or None if unknown. Raises ClientError for a bad metadata document.

    ``session`` must be a system session: client rows are not tenant data.
    """
    if not client_id or len(client_id) > MAX_URI_LENGTH:
        return None
    client = await session.get(OAuthClient, client_id)
    if not is_cimd_client_id(client_id):
        return client
    now = datetime.now(UTC)
    if client is not None and client.fetched_at and now - client.fetched_at < CIMD_CACHE:
        return client
    fields = _from_metadata_document(client_id, await fetch(client_id))
    if client is None:
        client = OAuthClient(client_id=client_id, kind="cimd", **fields)
        session.add(client)
    else:
        for key, value in fields.items():
            setattr(client, key, value)
    client.fetched_at = now
    await session.flush()
    return client


UNUSED_CLIENT_TTL = timedelta(hours=24)


async def forget_unused_clients(session: AsyncSession, now: datetime | None = None) -> int:
    """Registration is open (MCP clients register themselves), so delete registered
    clients that never completed a connection within a day."""
    cutoff = (now or datetime.now(UTC)) - UNUSED_CLIENT_TTL
    result = await session.execute(
        delete(OAuthClient).where(
            OAuthClient.kind == "dcr",
            OAuthClient.created_at < cutoff,
            ~exists(select(AiConnection.id).where(AiConnection.client_id == OAuthClient.client_id)),
        )
    )
    return result.rowcount or 0


async def register_client(session: AsyncSession, meta: dict[str, Any]) -> OAuthClient:
    """RFC 7591 registration. Every client is registered as public (PKCE, no secret);
    the response says token_endpoint_auth_method "none", which RFC 7591 lets the
    server decide whatever the client asked for."""
    grants = meta.get("grant_types", ["authorization_code"])
    if not isinstance(grants, list) or "authorization_code" not in grants:
        raise ClientError("grant_types must include authorization_code")
    if any(g not in ("authorization_code", "refresh_token") for g in grants):
        raise ClientError("only authorization_code and refresh_token are supported")
    await forget_unused_clients(session)
    client = OAuthClient(
        client_id="gmc_" + secrets.token_urlsafe(18),
        kind="dcr",
        client_name=_text(meta, "client_name") or "Unnamed app",
        client_uri=_https(meta, "client_uri"),
        logo_uri=_https(meta, "logo_uri"),
        redirect_uris=_check_redirect_uris(meta.get("redirect_uris")),
    )
    session.add(client)
    await session.flush()
    return client
