"""WorkOS AuthKit client for portal sign-in (hosted login page).

Uses the WorkOS User Management REST API directly:
https://workos.com/docs/reference/user-management/authentication
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlencode

import httpx

from getmatics.config import Settings
from getmatics.tenancy.service import IdentityProfile


class AuthError(Exception):
    pass


@dataclass(frozen=True)
class AuthResult:
    profile: IdentityProfile
    workos_session_id: str | None


class IdentityProvider(Protocol):
    def authorization_url(self, state: str) -> str: ...

    async def authenticate(self, code: str) -> AuthResult: ...

    def logout_url(self, workos_session_id: str, return_to: str) -> str: ...


def _session_id_from_access_token(token: str | None) -> str | None:
    """Read the ``sid`` claim. Only used to end the WorkOS session on logout, so the
    token's signature is not needed here; it came straight from WorkOS over TLS."""
    if not token or token.count(".") != 2:
        return None
    try:
        part = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except ValueError:
        return None
    sid = claims.get("sid")
    return sid if isinstance(sid, str) else None


class WorkOSAuthKit:
    def __init__(self, settings: Settings, http: httpx.AsyncClient | None = None):
        self._client_id = settings.workos_client_id
        self._api_key = settings.workos_api_key.get_secret_value()
        self._base = settings.workos_api_base_url.rstrip("/")
        self._redirect_uri = settings.auth_callback_url
        self._http = http

    def authorization_url(self, state: str) -> str:
        query = urlencode(
            {
                "client_id": self._client_id,
                "redirect_uri": self._redirect_uri,
                "response_type": "code",
                "provider": "authkit",
                "state": state,
            }
        )
        return f"{self._base}/user_management/authorize?{query}"

    async def authenticate(self, code: str) -> AuthResult:
        body = {
            "client_id": self._client_id,
            "client_secret": self._api_key,
            "grant_type": "authorization_code",
            "code": code,
        }
        url = f"{self._base}/user_management/authenticate"
        try:
            if self._http is not None:
                resp = await self._http.post(url, json=body)
            else:
                async with httpx.AsyncClient(timeout=15) as http:
                    resp = await http.post(url, json=body)
        except httpx.HTTPError as exc:
            raise AuthError("Could not reach WorkOS") from exc
        if resp.status_code != 200:
            # The body may echo request details; log only the status.
            raise AuthError(f"WorkOS rejected the sign-in (HTTP {resp.status_code})")
        data = resp.json()
        user = data.get("user") or {}
        if not user.get("id") or not user.get("email"):
            raise AuthError("WorkOS response had no user")
        return AuthResult(
            profile=IdentityProfile(
                workos_user_id=user["id"],
                email=user["email"],
                first_name=user.get("first_name"),
                last_name=user.get("last_name"),
                email_verified=bool(user.get("email_verified")),
            ),
            workos_session_id=_session_id_from_access_token(data.get("access_token")),
        )

    def logout_url(self, workos_session_id: str, return_to: str) -> str:
        query = urlencode({"session_id": workos_session_id, "return_to": return_to})
        return f"{self._base}/user_management/sessions/logout?{query}"

    # --- invitation emails -----------------------------------------------------
    # https://workos.com/docs/reference/authkit/invitation/send
    # WorkOS sends the email; acceptance happens in getmatics (the signed-in user's
    # verified email must match), so only the id is kept, never the WorkOS token.

    async def _post(self, path: str, body: dict | None = None) -> httpx.Response:
        url = f"{self._base}{path}"
        headers = {"Authorization": f"Bearer {self._api_key}"}
        if self._http is not None:
            return await self._http.post(url, json=body or {}, headers=headers)
        async with httpx.AsyncClient(timeout=15) as http:
            return await http.post(url, json=body or {}, headers=headers)

    async def send_invitation(self, email: str, expires_in_days: int) -> str | None:
        """Ask WorkOS to email an invitation. Returns its id, or None when WorkOS is
        not configured or refused (the caller then offers the copy link)."""
        if not self._api_key:
            return None
        try:
            resp = await self._post(
                "/user_management/invitations",
                {"email": email, "expires_in_days": expires_in_days},
            )
        except httpx.HTTPError:
            return None
        if resp.status_code not in (200, 201):
            return None
        return resp.json().get("id")

    async def revoke_invitation(self, invitation_id: str) -> None:
        if not self._api_key or not invitation_id:
            return
        try:
            await self._post(f"/user_management/invitations/{invitation_id}/revoke")
        except httpx.HTTPError:
            pass
