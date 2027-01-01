"""WorkOS client for portal sign-in.

Our own pages (/login/, /signup/ ...) collect the email and password; WorkOS stores and
checks them, sends the verification and password reset emails, and runs Google sign-in.
Uses the WorkOS User Management REST API directly:
https://workos.com/docs/reference/authkit/authentication
https://workos.com/docs/reference/authkit/authentication-errors
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import quote, urlencode

import httpx

from getmatics.config import Settings
from getmatics.tenancy.service import IdentityProfile

GOOGLE = "GoogleOAuth"
HOSTED = "authkit"  # WorkOS's own login page, for steps our pages do not have


class AuthError(Exception):
    """WorkOS could not be reached or gave an answer we cannot use."""


class AuthRefused(AuthError):
    """WorkOS answered no, or asks for another step first. ``code`` says which."""

    def __init__(self, status: int, data: dict):
        # OAuth-style errors use "error", the others "code".
        self.status = status
        self.code = str(data.get("code") or data.get("error") or "")
        self.reasons: list[dict] = [e for e in data.get("errors") or [] if isinstance(e, dict)]
        self.data = data
        # The body may echo request details (emails); keep only codes in the message.
        super().__init__(f"WorkOS refused (HTTP {status}, {self.code or 'no code'})")

    def has(self, code: str) -> bool:
        return self.code == code or any(r.get("code") == code for r in self.reasons)


@dataclass(frozen=True)
class Client:
    """The visitor's address and browser, passed on for WorkOS's own abuse checks."""

    ip: str | None = None
    user_agent: str | None = None

    def fields(self) -> dict[str, str]:
        pairs = {"ip_address": self.ip, "user_agent": self.user_agent}
        return {k: v for k, v in pairs.items() if v}


@dataclass(frozen=True)
class AuthResult:
    profile: IdentityProfile
    workos_session_id: str | None


class IdentityProvider(Protocol):
    def authorization_url(self, state: str, provider: str = GOOGLE) -> str: ...

    async def authenticate(self, code: str) -> AuthResult: ...

    async def sign_in(self, email: str, password: str, client: Client) -> AuthResult: ...

    async def sign_up(
        self, email: str, password: str, first_name: str, last_name: str, client: Client
    ) -> None: ...

    async def verify_email(self, code: str, pending_token: str, client: Client) -> AuthResult: ...

    async def resend_verification(self, verification_id: str) -> None: ...

    async def send_password_reset(self, email: str) -> None: ...

    async def reset_password(self, token: str, password: str) -> str: ...

    async def end_session(self, workos_session_id: str) -> None: ...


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

    def authorization_url(self, state: str, provider: str = GOOGLE) -> str:
        query = urlencode(
            {
                "client_id": self._client_id,
                "redirect_uri": self._redirect_uri,
                "response_type": "code",
                "provider": provider,
                "state": state,
            }
        )
        return f"{self._base}/user_management/authorize?{query}"

    async def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        """One API call. Raises AuthRefused for a 4xx answer and AuthError otherwise."""
        url = f"{self._base}{path}"
        kwargs: dict = {"headers": {"Authorization": f"Bearer {self._api_key}"}}
        if body is not None:
            kwargs["json"] = body
        try:
            if self._http is not None:
                resp = await self._http.request(method, url, **kwargs)
            else:
                async with httpx.AsyncClient(timeout=15) as http:
                    resp = await http.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise AuthError("Could not reach WorkOS") from exc
        try:
            data = resp.json()
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        if 400 <= resp.status_code < 500:
            raise AuthRefused(resp.status_code, data)
        if resp.status_code >= 300:
            raise AuthError(f"WorkOS failed (HTTP {resp.status_code})")
        return data

    async def _authenticate(self, grant_type: str, **fields: str) -> AuthResult:
        data = await self._call(
            "POST",
            "/user_management/authenticate",
            {
                "client_id": self._client_id,
                "client_secret": self._api_key,
                "grant_type": grant_type,
                **fields,
            },
        )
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

    async def authenticate(self, code: str) -> AuthResult:
        """Finish a sign-in that went through Google or WorkOS's own page."""
        return await self._authenticate("authorization_code", code=code)

    async def sign_in(self, email: str, password: str, client: Client) -> AuthResult:
        return await self._authenticate(
            "password", email=email, password=password, **client.fields()
        )

    async def sign_up(
        self, email: str, password: str, first_name: str, last_name: str, client: Client
    ) -> None:
        names = {"first_name": first_name, "last_name": last_name}
        await self._call(
            "POST",
            "/user_management/users",
            {
                "email": email,
                "password": password,
                **{k: v for k, v in names.items() if v},
                **client.fields(),
            },
        )

    async def verify_email(self, code: str, pending_token: str, client: Client) -> AuthResult:
        return await self._authenticate(
            "urn:workos:oauth:grant-type:email-verification:code",
            code=code,
            pending_authentication_token=pending_token,
            **client.fields(),
        )

    async def resend_verification(self, verification_id: str) -> None:
        path = f"/user_management/email_verification/{quote(verification_id, safe='')}"
        user_id = (await self._call("GET", path)).get("user_id")
        if not user_id:
            raise AuthError("WorkOS email verification had no user")
        await self._call("POST", f"/user_management/users/{user_id}/email_verification/send")

    async def send_password_reset(self, email: str) -> None:
        """WorkOS emails a link to the "Password reset URL" set in its dashboard."""
        await self._call("POST", "/user_management/password_reset", {"email": email})

    async def reset_password(self, token: str, password: str) -> str:
        """Set the new password (WorkOS also ends its sessions). Returns the email."""
        data = await self._call(
            "POST",
            "/user_management/password_reset/confirm",
            {"token": token, "new_password": password},
        )
        return (data.get("user") or {}).get("email") or ""

    async def end_session(self, workos_session_id: str) -> None:
        await self._call(
            "POST", "/user_management/sessions/revoke", {"session_id": workos_session_id}
        )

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
