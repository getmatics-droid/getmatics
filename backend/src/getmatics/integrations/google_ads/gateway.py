"""HTTP client for Google OAuth and the Google Ads API (REST)."""

from __future__ import annotations

import base64
import json
import logging
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlencode

import httpx

from getmatics.config import Settings

log = logging.getLogger(__name__)

ADWORDS_SCOPE = "https://www.googleapis.com/auth/adwords"
SCOPES = ("openid", "email", ADWORDS_SCOPE)

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"


class GoogleError(Exception):
    """A failure we can explain to the user. ``str(exc)`` is safe to show and store."""


class ReconnectNeeded(GoogleError):
    """Google refused the refresh token: revoked, expired, or the password changed."""


class GoogleAdsApiError(GoogleError):
    def __init__(self, message: str, reasons: list[str], http_status: int):
        super().__init__(message)
        self.reasons = reasons
        self.http_status = http_status

    @property
    def quota(self) -> bool:
        return bool(QUOTA_REASONS.intersection(self.reasons)) or self.http_status == 429

    @property
    def retryable(self) -> bool:
        return self.http_status >= 500 or "INTERNAL_ERROR" in self.reasons

    @property
    def fatal(self) -> bool:
        """True if no account will work (project or API problem), not just this one."""
        return bool(PROJECT_LEVEL_REASONS.intersection(self.reasons)) or self.http_status == 401


# Quota errors: wait, do not count as a failed attempt.
QUOTA_REASONS = {"RESOURCE_EXHAUSTED", "RESOURCE_TEMPORARILY_EXHAUSTED"}

# Errors that mean the Cloud project itself cannot read real accounts.
PROJECT_LEVEL_REASONS = {
    "CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION",
    "ACTION_NOT_PERMITTED",
    "DEVELOPER_TOKEN_NOT_APPROVED",
    "SERVICE_DISABLED",
    "ACCESS_TOKEN_SCOPE_INSUFFICIENT",
}

_FRIENDLY = {
    "CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION": (
        "This app's Google Cloud project can only read test accounts. Apply for Explorer "
        "access on the Google Ads API Overview page in the Cloud console, then refresh."
    ),
    "ACTION_NOT_PERMITTED": (
        "This app's Google Cloud project is not approved to read real Google Ads accounts "
        "yet (Explorer access or higher is needed)."
    ),
    "DEVELOPER_TOKEN_NOT_APPROVED": (
        "This app's Google Cloud project is not approved to read real Google Ads accounts "
        "yet (Explorer access or higher is needed)."
    ),
    "SERVICE_DISABLED": (
        "The Google Ads API is not enabled in this app's Google Cloud project. Enable it "
        "under APIs & Services, wait a few minutes, then refresh."
    ),
    "ACCESS_TOKEN_SCOPE_INSUFFICIENT": (
        "Google did not grant access to Google Ads. Connect again and allow Google Ads access."
    ),
    "USER_PERMISSION_DENIED": "This Google user cannot access the account.",
    "CUSTOMER_NOT_ENABLED": "The account is not active (cancelled or not set up).",
}


@dataclass(frozen=True)
class TokenGrant:
    refresh_token: str
    access_token: str
    scopes: frozenset[str]
    email: str | None


def _email_from_id_token(id_token: str | None) -> str | None:
    """Read the email claim. Display only: the token came straight from Google over TLS."""
    if not id_token or id_token.count(".") != 2:
        return None
    part = id_token.split(".")[1]
    try:
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except ValueError:
        return None
    email = claims.get("email")
    return email if isinstance(email, str) else None


def _error_reasons(body: Any) -> list[str]:
    """Collect error codes from a Google error body (Ads failure codes and rpc reasons)."""
    reasons: list[str] = []
    error = body.get("error") if isinstance(body, dict) else None
    if not isinstance(error, dict):
        return reasons
    for detail in error.get("details") or []:
        if not isinstance(detail, dict):
            continue
        if isinstance(detail.get("reason"), str):  # google.rpc.ErrorInfo
            reasons.append(detail["reason"])
        for item in detail.get("errors") or []:  # GoogleAdsFailure
            code = item.get("errorCode") if isinstance(item, dict) else None
            if isinstance(code, dict):
                reasons.extend(str(v) for v in code.values())
    if not reasons and isinstance(error.get("status"), str):
        reasons.append(error["status"])
    return reasons


def _api_error(resp: httpx.Response) -> GoogleAdsApiError:
    try:
        body = resp.json()
    except ValueError:
        body = {}
    reasons = _error_reasons(body)
    message = next((_FRIENDLY[r] for r in reasons if r in _FRIENDLY), None)
    if message is None:
        message = f"Google Ads API error (HTTP {resp.status_code}: {', '.join(reasons) or '?'})"
    return GoogleAdsApiError(message, reasons, resp.status_code)


class GoogleAdsGateway(Protocol):
    def authorization_url(self, state: str, login_hint: str | None = None) -> str: ...

    async def exchange_code(self, code: str) -> TokenGrant: ...

    async def access_token(self, refresh_token: str) -> str: ...

    async def revoke(self, token: str) -> None: ...

    async def list_accessible_customers(self, access_token: str) -> list[int]: ...

    async def search(
        self, access_token: str, customer_id: int, login_customer_id: int | None, query: str
    ) -> list[dict[str, Any]]: ...


class GoogleAdsRest:
    def __init__(self, settings: Settings, http: httpx.AsyncClient | None = None):
        self._client_id = settings.google_oauth_client_id
        self._client_secret = settings.google_oauth_client_secret.get_secret_value()
        self._redirect_uri = settings.google_ads_callback_url
        self._api = (
            f"{settings.google_ads_api_base_url.rstrip('/')}/{settings.google_ads_api_version}"
        )
        self._http = http
        # Google Ads API requests made by this client, for quota tracking.
        self.request_count = 0

    async def _post(self, url: str, **kwargs: Any) -> httpx.Response:
        try:
            if self._http is not None:
                return await self._http.post(url, **kwargs)
            async with httpx.AsyncClient(timeout=60) as http:
                return await http.post(url, **kwargs)
        except httpx.HTTPError as exc:
            raise GoogleError("Could not reach Google. Please try again.") from exc

    async def _get(self, url: str, **kwargs: Any) -> httpx.Response:
        try:
            if self._http is not None:
                return await self._http.get(url, **kwargs)
            async with httpx.AsyncClient(timeout=60) as http:
                return await http.get(url, **kwargs)
        except httpx.HTTPError as exc:
            raise GoogleError("Could not reach Google. Please try again.") from exc

    # OAuth ---------------------------------------------------------------

    def authorization_url(self, state: str, login_hint: str | None = None) -> str:
        params = {
            "client_id": self._client_id,
            "redirect_uri": self._redirect_uri,
            "response_type": "code",
            "scope": " ".join(SCOPES),
            "access_type": "offline",  # we need a refresh token for background sync
            "prompt": "consent",  # always return a refresh token, also on reconnect
            "include_granted_scopes": "true",
            "state": state,
        }
        if login_hint:
            params["login_hint"] = login_hint
        return f"{AUTHORIZE_URL}?{urlencode(params)}"

    async def exchange_code(self, code: str) -> TokenGrant:
        resp = await self._post(
            TOKEN_URL,
            data={
                "code": code,
                "client_id": self._client_id,
                "client_secret": self._client_secret,
                "redirect_uri": self._redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        if resp.status_code != 200:
            # The body can echo request details; log only the status.
            log.warning("google code exchange failed", extra={"status": resp.status_code})
            raise GoogleError("Google did not accept the sign-in. Please connect again.")
        data = resp.json()
        if not data.get("refresh_token"):
            raise GoogleError("Google did not return offline access. Please connect again.")
        return TokenGrant(
            refresh_token=data["refresh_token"],
            access_token=data["access_token"],
            scopes=frozenset(str(data.get("scope", "")).split()),
            email=_email_from_id_token(data.get("id_token")),
        )

    async def access_token(self, refresh_token: str) -> str:
        resp = await self._post(
            TOKEN_URL,
            data={
                "refresh_token": refresh_token,
                "client_id": self._client_id,
                "client_secret": self._client_secret,
                "grant_type": "refresh_token",
            },
        )
        if resp.status_code == 200:
            return resp.json()["access_token"]
        try:
            error = resp.json().get("error")
        except ValueError:
            error = None
        if error in ("invalid_grant", "unauthorized_client"):
            raise ReconnectNeeded(
                "Google no longer accepts this connection (access was removed or expired). "
                "Please reconnect Google Ads."
            )
        raise GoogleError(f"Google token refresh failed (HTTP {resp.status_code}).")

    async def revoke(self, token: str) -> None:
        try:
            await self._post(REVOKE_URL, data={"token": token})
        except GoogleError:
            log.warning("google token revoke failed; deleting our copy anyway")

    # Google Ads API ------------------------------------------------------

    def _headers(self, access_token: str, login_customer_id: int | None) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {access_token}"}
        if login_customer_id:
            headers["login-customer-id"] = str(login_customer_id)
        return headers

    async def list_accessible_customers(self, access_token: str) -> list[int]:
        resp = await self._get(
            f"{self._api}/customers:listAccessibleCustomers",
            headers=self._headers(access_token, None),
        )
        if resp.status_code != 200:
            raise _api_error(resp)
        names = resp.json().get("resourceNames") or []
        return [int(n.split("/")[-1]) for n in names]

    async def search(
        self, access_token: str, customer_id: int, login_customer_id: int | None, query: str
    ) -> list[dict[str, Any]]:
        """Run a GAQL query and return all result rows (follows page tokens)."""
        rows: list[dict[str, Any]] = []
        body: dict[str, Any] = {"query": query}
        url = f"{self._api}/customers/{customer_id}/googleAds:search"
        while True:
            self.request_count += 1
            resp = await self._post(
                url, json=body, headers=self._headers(access_token, login_customer_id)
            )
            if resp.status_code != 200:
                raise _api_error(resp)
            data = resp.json()
            rows.extend(data.get("results") or [])
            token = data.get("nextPageToken")
            if not token:
                return rows
            body = {"query": query, "pageToken": token}
