"""HTTP client for Google Analytics 4 (Admin + Data API) and Search Console (REST).

Uses the same Google OAuth client as Google Ads, with its own read-only scopes and
callback. Each product is connected on its own, so someone who only wants Search
Console never grants Analytics access (and nobody grants anything for Google Ads
here).
"""

from __future__ import annotations

import logging
from typing import Any, Protocol
from urllib.parse import quote, urlencode

import httpx

from getmatics.config import Settings
from getmatics.integrations.google_ads.gateway import (
    AUTHORIZE_URL,
    GoogleAdsRest,
    GoogleError,
    ReconnectNeeded,
    TokenGrant,
    _error_reasons,
)

log = logging.getLogger(__name__)

ANALYTICS_SCOPE = "https://www.googleapis.com/auth/analytics.readonly"
SEARCH_CONSOLE_SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
SCOPE_FOR = {"google_analytics": ANALYTICS_SCOPE, "search_console": SEARCH_CONSOLE_SCOPE}

ADMIN_API = "https://analyticsadmin.googleapis.com/v1beta"
DATA_API = "https://analyticsdata.googleapis.com/v1beta"
GSC_API = "https://www.googleapis.com/webmasters/v3"

GA_PAGE_ROWS = 100_000  # rows per runReport call (the API allows up to 250,000)
GSC_PAGE_ROWS = 25_000  # Search Console's maximum rows per call

_FRIENDLY = {
    "SERVICE_DISABLED": (
        "The {api} is not enabled in this app's Google Cloud project. Enable it under "
        "APIs & Services, wait a few minutes, then sync again."
    ),
    "ACCESS_TOKEN_SCOPE_INSUFFICIENT": (
        "Google did not grant read access to {product}. Connect again and allow access."
    ),
    "PERMISSION_DENIED": "This Google login no longer has access to it.",
}


class WebApiError(GoogleError):
    def __init__(self, message: str, reasons: list[str], http_status: int):
        super().__init__(message)
        self.reasons = reasons
        self.http_status = http_status

    @property
    def retryable(self) -> bool:
        return self.http_status >= 500 or self.http_status == 429


def _api_error(resp: httpx.Response, api: str, product: str) -> WebApiError:
    try:
        body = resp.json()
    except ValueError:
        body = {}
    reasons = _error_reasons(body)
    message = next(
        (_FRIENDLY[r].format(api=api, product=product) for r in reasons if r in _FRIENDLY), None
    )
    if message is None and resp.status_code == 429:
        message = f"{product} asked us to slow down (quota). We will try again shortly."
    if message is None and resp.status_code == 403:
        message = _FRIENDLY["PERMISSION_DENIED"]
    if message is None:
        message = f"{product} API error (HTTP {resp.status_code}: {', '.join(reasons) or '?'})"
    return WebApiError(message, reasons, resp.status_code)


class GoogleWebGateway(Protocol):
    def authorization_url(self, state: str, scope: str, login_hint: str | None = None) -> str: ...

    async def exchange_code(self, code: str) -> TokenGrant: ...

    async def access_token(self, refresh_token: str) -> str: ...

    async def revoke(self, token: str) -> None: ...

    async def ga_properties(self, access_token: str) -> list[dict[str, Any]]: ...

    async def ga_property(self, access_token: str, property_id: str) -> dict[str, Any]: ...

    async def ga_report(
        self, access_token: str, property_id: str, body: dict[str, Any]
    ) -> list[dict[str, Any]]: ...

    async def gsc_sites(self, access_token: str) -> list[dict[str, Any]]: ...

    async def gsc_query(
        self, access_token: str, site_url: str, body: dict[str, Any], max_rows: int
    ) -> list[dict[str, Any]]: ...


class GoogleWebRest(GoogleAdsRest):
    """OAuth helpers come from the Google Ads client (same OAuth client and token
    endpoints); only the callback URL and the scopes differ."""

    def __init__(self, settings: Settings, http: httpx.AsyncClient | None = None):
        super().__init__(settings, http)
        self._redirect_uri = settings.google_web_callback_url

    def authorization_url(self, state: str, scope: str, login_hint: str | None = None) -> str:  # type: ignore[override]
        params = {
            "client_id": self._client_id,
            "redirect_uri": self._redirect_uri,
            "response_type": "code",
            "scope": f"openid email {scope}",
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
        }
        if login_hint:
            params["login_hint"] = login_hint
        return f"{AUTHORIZE_URL}?{urlencode(params)}"

    async def access_token(self, refresh_token: str) -> str:
        try:
            return await super().access_token(refresh_token)
        except ReconnectNeeded as exc:
            raise ReconnectNeeded(
                "Google no longer accepts this connection (access was removed or expired). "
                "Please connect again."
            ) from exc

    async def _get_json(self, url: str, token: str, api: str, product: str) -> dict[str, Any]:
        resp = await self._get(url, headers={"Authorization": f"Bearer {token}"})
        if resp.status_code != 200:
            raise _api_error(resp, api, product)
        return resp.json()

    async def _post_json(
        self, url: str, token: str, body: dict[str, Any], api: str, product: str
    ) -> dict[str, Any]:
        resp = await self._post(url, json=body, headers={"Authorization": f"Bearer {token}"})
        if resp.status_code != 200:
            raise _api_error(resp, api, product)
        return resp.json()

    # Google Analytics ------------------------------------------------------

    async def ga_properties(self, access_token: str) -> list[dict[str, Any]]:
        """Every GA4 property the login can read: id, name, account name."""
        out: list[dict[str, Any]] = []
        token = ""
        while True:
            url = f"{ADMIN_API}/accountSummaries?pageSize=200"
            if token:
                url += f"&pageToken={quote(token)}"
            data = await self._get_json(
                url, access_token, "Google Analytics Admin API", "Google Analytics"
            )
            for account in data.get("accountSummaries") or []:
                for p in account.get("propertySummaries") or []:
                    pid = str(p.get("property", "")).split("/")[-1]
                    if pid:
                        out.append(
                            {
                                "id": pid,
                                "name": p.get("displayName"),
                                "account_name": account.get("displayName"),
                            }
                        )
            token = data.get("nextPageToken") or ""
            if not token:
                return out

    async def ga_property(self, access_token: str, property_id: str) -> dict[str, Any]:
        data = await self._get_json(
            f"{ADMIN_API}/properties/{property_id}",
            access_token,
            "Google Analytics Admin API",
            "Google Analytics",
        )
        return {
            "name": data.get("displayName"),
            "currency_code": data.get("currencyCode"),
            "time_zone": data.get("timeZone"),
        }

    async def ga_report(
        self, access_token: str, property_id: str, body: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """runReport, all pages. Rows as {dimension or metric name: value}."""
        rows: list[dict[str, Any]] = []
        offset = 0
        while True:
            page = {**body, "limit": GA_PAGE_ROWS, "offset": offset}
            data = await self._post_json(
                f"{DATA_API}/properties/{property_id}:runReport",
                access_token,
                page,
                "Google Analytics Data API",
                "Google Analytics",
            )
            dims = [h["name"] for h in data.get("dimensionHeaders") or []]
            mets = [h["name"] for h in data.get("metricHeaders") or []]
            batch = data.get("rows") or []
            for r in batch:
                values = (r.get("dimensionValues") or []) + (r.get("metricValues") or [])
                row = {n: v.get("value") for n, v in zip(dims + mets, values, strict=False)}
                rows.append(row)
            offset += len(batch)
            if not batch or offset >= int(data.get("rowCount") or 0):
                return rows

    # Search Console --------------------------------------------------------

    async def gsc_sites(self, access_token: str) -> list[dict[str, Any]]:
        data = await self._get_json(
            f"{GSC_API}/sites", access_token, "Google Search Console API", "Search Console"
        )
        return [
            {"id": s["siteUrl"], "permission": s.get("permissionLevel")}
            for s in data.get("siteEntry") or []
            if s.get("siteUrl") and s.get("permissionLevel") != "siteUnverifiedUser"
        ]

    async def gsc_query(
        self, access_token: str, site_url: str, body: dict[str, Any], max_rows: int
    ) -> list[dict[str, Any]]:
        """searchAnalytics.query, paged, up to ``max_rows`` rows."""
        rows: list[dict[str, Any]] = []
        url = f"{GSC_API}/sites/{quote(site_url, safe='')}/searchAnalytics/query"
        while len(rows) < max_rows:
            page = {**body, "rowLimit": GSC_PAGE_ROWS, "startRow": len(rows)}
            data = await self._post_json(
                url, access_token, page, "Google Search Console API", "Search Console"
            )
            batch = data.get("rows") or []
            rows.extend(batch)
            if len(batch) < GSC_PAGE_ROWS:
                break
        return rows[:max_rows]
