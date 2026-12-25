"""Authorization codes, tokens and connections.

Tokens are opaque random strings; only their SHA-256 is stored. The MCP server
checks every token against the database, so revoking a connection in the portal
takes effect on the next tool call. Refresh tokens rotate on every use.

All functions here take a system session (codes and tokens are not tenant data).
Who may connect which workspace is checked by the consent route with the user's
own tenant session before anything is written.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.config import get_settings
from getmatics.oauth import SCOPE
from getmatics.oauth.models import AiConnection, OAuthClient, OAuthCode, OAuthToken

CODE_TTL = timedelta(minutes=5)
LAST_USED_GRANULARITY = timedelta(minutes=5)


class GrantError(Exception):
    """An OAuth error for the token endpoint (RFC 6749 section 5.2)."""

    def __init__(self, error: str, description: str):
        super().__init__(description)
        self.error = error
        self.description = description


def _hash(value: str) -> bytes:
    return hashlib.sha256(value.encode()).digest()


def _now() -> datetime:
    return datetime.now(UTC)


def canonical_resource(value: str | None) -> str | None:
    """Our MCP resource URL if ``value`` names it (or is empty), else None."""
    resource = get_settings().mcp_resource
    if not value:
        return resource
    wanted = value.rstrip("/")
    return resource if wanted in (resource, get_settings().mcp_base_url.rstrip("/")) else None


def pkce_matches(verifier: str, challenge: str) -> bool:
    if not 43 <= len(verifier) <= 128:
        return False
    digest = hashlib.sha256(verifier.encode("ascii", "ignore")).digest()
    expected = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    return secrets.compare_digest(expected, challenge)


async def approve(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    client: OAuthClient,
    redirect_uri: str,
    code_challenge: str,
) -> str:
    """Record the user's approval and return a one-time authorization code.

    Approving the same app for the same workspace again reuses the connection, so
    the portal shows one row per app and workspace.
    """
    connection = await session.scalar(
        select(AiConnection).where(
            AiConnection.user_id == user_id,
            AiConnection.workspace_id == workspace_id,
            AiConnection.client_id == client.client_id,
            AiConnection.revoked_at.is_(None),
        )
    )
    if connection is None:
        connection = AiConnection(
            id=uuid.uuid4(),
            user_id=user_id,
            workspace_id=workspace_id,
            client_id=client.client_id,
            client_name=client.client_name or "Unnamed app",
            scopes=SCOPE,
            resource=get_settings().mcp_resource,
        )
        session.add(connection)
        await session.flush()
    code = secrets.token_urlsafe(32)
    session.add(
        OAuthCode(
            code_hash=_hash(code),
            connection_id=connection.id,
            redirect_uri=redirect_uri,
            code_challenge=code_challenge,
            expires_at=_now() + CODE_TTL,
        )
    )
    await session.flush()
    return code


@dataclass
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int
    scope: str

    def as_response(self) -> dict:
        return {
            "access_token": self.access_token,
            "token_type": "Bearer",
            "expires_in": self.expires_in,
            "refresh_token": self.refresh_token,
            "scope": self.scope,
        }


async def _issue(session: AsyncSession, connection: AiConnection) -> TokenPair:
    settings = get_settings()
    access = "gma_" + secrets.token_urlsafe(32)
    refresh = "gmr_" + secrets.token_urlsafe(32)
    now = _now()
    session.add_all(
        [
            OAuthToken(
                token_hash=_hash(access),
                connection_id=connection.id,
                kind="access",
                expires_at=now + timedelta(seconds=settings.oauth_access_token_seconds),
            ),
            OAuthToken(
                token_hash=_hash(refresh),
                connection_id=connection.id,
                kind="refresh",
                expires_at=now + timedelta(days=settings.oauth_refresh_token_days),
            ),
        ]
    )
    await session.flush()
    return TokenPair(access, refresh, settings.oauth_access_token_seconds, connection.scopes)


async def _revoke_all_tokens(session: AsyncSession, connection_id: uuid.UUID) -> None:
    await session.execute(
        update(OAuthToken)
        .where(OAuthToken.connection_id == connection_id, OAuthToken.revoked_at.is_(None))
        .values(revoked_at=_now())
    )


async def exchange_code(
    session: AsyncSession,
    *,
    client_id: str,
    code: str,
    redirect_uri: str | None,
    code_verifier: str | None,
    resource: str | None,
) -> TokenPair:
    row = await session.get(OAuthCode, _hash(code), with_for_update=True)
    if row is None or row.expires_at < _now():
        raise GrantError("invalid_grant", "The authorization code is invalid or expired.")
    connection = await session.get(AiConnection, row.connection_id)
    if row.used_at is not None:
        # A code used twice may have been stolen: end what the first use produced.
        if connection is not None:
            await _revoke_all_tokens(session, connection.id)
        raise GrantError("invalid_grant", "The authorization code was already used.")
    row.used_at = _now()
    if connection is None or connection.revoked_at is not None:
        raise GrantError("invalid_grant", "This connection was revoked.")
    if connection.client_id != client_id:
        raise GrantError("invalid_grant", "The code was issued to another client.")
    if redirect_uri != row.redirect_uri:
        raise GrantError("invalid_grant", "redirect_uri does not match the authorization request.")
    if not code_verifier or not pkce_matches(code_verifier, row.code_challenge):
        raise GrantError("invalid_grant", "PKCE verification failed.")
    if canonical_resource(resource) != connection.resource:
        raise GrantError("invalid_target", "Tokens are only issued for this MCP server.")
    return await _issue(session, connection)


async def refresh(
    session: AsyncSession, *, client_id: str, refresh_token: str, resource: str | None
) -> TokenPair:
    row = await session.get(OAuthToken, _hash(refresh_token), with_for_update=True)
    if row is None or row.kind != "refresh" or row.revoked_at or row.expires_at < _now():
        raise GrantError("invalid_grant", "The refresh token is invalid or expired.")
    connection = await session.get(AiConnection, row.connection_id)
    if connection is None or connection.revoked_at is not None:
        raise GrantError("invalid_grant", "This connection was revoked.")
    if connection.client_id != client_id:
        raise GrantError("invalid_grant", "The refresh token was issued to another client.")
    if canonical_resource(resource) != connection.resource:
        raise GrantError("invalid_target", "Tokens are only issued for this MCP server.")
    row.revoked_at = _now()
    return await _issue(session, connection)


async def revoke_token(session: AsyncSession, token: str) -> None:
    """RFC 7009: revoke one token (a refresh token takes its connection's tokens too)."""
    row = await session.get(OAuthToken, _hash(token))
    if row is None or row.revoked_at:
        return
    if row.kind == "refresh":
        await _revoke_all_tokens(session, row.connection_id)
    else:
        row.revoked_at = _now()


async def revoke_connection(session: AsyncSession, connection_id: uuid.UUID) -> None:
    await session.execute(
        update(AiConnection)
        .where(AiConnection.id == connection_id, AiConnection.revoked_at.is_(None))
        .values(revoked_at=_now())
    )
    await _revoke_all_tokens(session, connection_id)


@dataclass(frozen=True)
class Grant:
    """What a valid access token lets the bearer do."""

    connection_id: uuid.UUID
    user_id: uuid.UUID
    workspace_id: uuid.UUID
    client_id: str
    scopes: list[str]
    resource: str
    expires_at: datetime


async def check_access_token(session: AsyncSession, token: str) -> Grant | None:
    """The grant behind an access token, or None if it is unknown, expired or revoked."""
    if not token.startswith("gma_"):
        return None
    row = (
        await session.execute(
            select(OAuthToken, AiConnection)
            .join(AiConnection, AiConnection.id == OAuthToken.connection_id)
            .where(OAuthToken.token_hash == _hash(token), OAuthToken.kind == "access")
        )
    ).first()
    if row is None:
        return None
    tok, connection = row
    now = _now()
    if tok.revoked_at or tok.expires_at < now or connection.revoked_at:
        return None
    if connection.last_used_at is None or now - connection.last_used_at > LAST_USED_GRANULARITY:
        connection.last_used_at = now
    return Grant(
        connection_id=connection.id,
        user_id=connection.user_id,
        workspace_id=connection.workspace_id,
        client_id=connection.client_id,
        scopes=connection.scopes.split(),
        resource=connection.resource,
        expires_at=tok.expires_at,
    )
