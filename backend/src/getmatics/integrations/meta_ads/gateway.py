"""HTTP client for Facebook Login for Business and the Meta Marketing API (Graph API).

Read-only: we ask for ``ads_read`` (reports) and, when offered, ``business_management``
(to list the ad accounts of business portfolios, e.g. an agency's client accounts).
Every request is signed with ``appsecret_proof`` as Meta recommends for server calls.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, Protocol
from urllib.parse import urlencode

import httpx

from getmatics.config import Settings

log = logging.getLogger(__name__)

ADS_READ = "ads_read"
BUSINESS_MANAGEMENT = "business_management"

# Error codes (developers.facebook.com/docs/marketing-api/error-reference).
_RECONNECT_CODES = {102, 190}
_RATE_LIMIT_CODES = {4, 17, 32, 341, 613}
_TEMPORARY_CODES = {1, 2}
# "Please reduce the amount of data you're asking for, then retry your request".
_TOO_MUCH_DATA_SUBCODES = {1487534}

ACCOUNT_FIELDS = "account_id,name,currency,timezone_name,account_status,business{id,name}"

# account_status numbers -> the status words we show (and store as google_status).
ACCOUNT_STATUS = {
    1: "ENABLED",
    2: "DISABLED",
    3: "UNSETTLED",
    7: "PENDING_RISK_REVIEW",
    8: "PENDING_SETTLEMENT",
    9: "IN_GRACE_PERIOD",
    100: "PENDING_CLOSURE",
    101: "CLOSED",
    201: "ENABLED",
    202: "CLOSED",
}

# Insights leave out deleted and archived ads unless they are asked for by status; we
# want every euro spent in the period, whatever happened to the ad since.
ALL_AD_STATUSES = [
    "ACTIVE",
    "PAUSED",
    "DELETED",
    "PENDING_REVIEW",
    "DISAPPROVED",
    "PREAPPROVED",
    "PENDING_BILLING_INFO",
    "CAMPAIGN_PAUSED",
    "ARCHIVED",
    "ADSET_PAUSED",
    "IN_PROCESS",
    "WITH_ISSUES",
]


class MetaError(Exception):
    """A failure we can explain to the user. ``str(exc)`` is safe to show and store."""


class MetaReconnectNeeded(MetaError):
    """Meta refused the token: expired, revoked, or the password changed."""


class MetaApiError(MetaError):
    def __init__(
        self,
        message: str,
        code: int | None,
        subcode: int | None,
        http_status: int,
        retry_after_minutes: int = 0,
    ):
        super().__init__(message)
        self.code = code
        self.subcode = subcode
        self.http_status = http_status
        self.retry_after_minutes = retry_after_minutes

    @property
    def rate_limited(self) -> bool:
        return (
            self.code in _RATE_LIMIT_CODES
            or (self.code is not None and 80000 <= self.code <= 80014)
            or self.http_status == 429
        )

    @property
    def too_much_data(self) -> bool:
        return self.subcode in _TOO_MUCH_DATA_SUBCODES

    @property
    def retryable(self) -> bool:
        return self.http_status >= 500 or self.code in _TEMPORARY_CODES

    @property
    def permission(self) -> bool:
        """The login may not read this account (or the app lacks a permission)."""
        return self.code == 10 or (self.code is not None and 200 <= self.code <= 299)


@dataclass(frozen=True)
class MetaGrant:
    access_token: str
    expires_at: datetime | None  # None: does not expire (system-user token)
    user_id: str
    name: str | None
    scopes: frozenset[str]
    token_type: str  # USER or SYSTEM_USER

    @property
    def label(self) -> str:
        """How the login is shown (and matched on reconnect): name and Meta id."""
        return f"{self.name or 'Meta user'} ({self.user_id})"


@dataclass
class MetaAccount:
    account_id: int
    name: str | None
    currency: str | None
    time_zone: str | None
    status: str | None
    business_id: int | None = None
    business_name: str | None = None
    # How we found it: "user" (directly), "owned" or "client" (a business portfolio).
    found_via: set[str] = field(default_factory=set)


def _usage_wait_minutes(resp: httpx.Response) -> int:
    """Minutes until Meta lifts a rate limit, from the business use case header."""
    raw = resp.headers.get("x-business-use-case-usage")
    if not raw:
        return 0
    try:
        data = json.loads(raw)
    except ValueError:
        return 0
    wait = 0
    for entries in data.values() if isinstance(data, dict) else []:
        for entry in entries if isinstance(entries, list) else []:
            if isinstance(entry, dict):
                wait = max(wait, int(entry.get("estimated_time_to_regain_access") or 0))
    return wait


def _api_error(resp: httpx.Response) -> MetaError:
    try:
        error = resp.json().get("error") or {}
    except (ValueError, AttributeError):
        error = {}
    code = error.get("code") if isinstance(error.get("code"), int) else None
    subcode = error.get("error_subcode") if isinstance(error.get("error_subcode"), int) else None
    meta_message = str(error.get("message") or "")
    if code in _RECONNECT_CODES:
        return MetaReconnectNeeded(
            "Meta no longer accepts this connection (it expired or access was removed). "
            "Please reconnect Meta Ads."
        )
    if "reduce the amount of data" in meta_message.lower():
        subcode = subcode or 1487534
    if code == 10 or (code is not None and 200 <= code <= 299):
        message = (
            "Meta did not allow reading this ad account. Check that the person who "
            "connected still has access to it, and that the getmatics app has ads_read."
        )
    elif code in _RATE_LIMIT_CODES or (code is not None and 80000 <= code <= 80014):
        message = "Meta's API limit was reached for now; the import continues later."
    else:
        message = f"Meta API error (HTTP {resp.status_code}, code {code or '?'})"
    return MetaApiError(message, code, subcode, resp.status_code, _usage_wait_minutes(resp))


class MetaAdsGateway(Protocol):
    request_count: int

    def authorization_url(self, state: str) -> str: ...

    async def exchange_code(self, code: str) -> MetaGrant: ...

    async def revoke(self, access_token: str) -> None: ...

    async def ad_accounts(self, access_token: str, scopes: frozenset[str]) -> list[MetaAccount]: ...

    async def get_all(
        self, access_token: str, path: str, params: dict[str, Any]
    ) -> list[dict[str, Any]]: ...

    async def insights(
        self,
        access_token: str,
        account_id: int,
        params: dict[str, Any],
        since: date,
        until: date,
    ) -> list[dict[str, Any]]: ...


def _listed_scopes(info: dict[str, Any]) -> set[str]:
    """Permissions debug_token lists, in scopes or granular_scopes."""
    scopes = {str(x) for x in info.get("scopes") or []}
    for g in info.get("granular_scopes") or []:
        if isinstance(g, dict) and g.get("scope"):
            scopes.add(str(g["scope"]))
    return scopes


class MetaAdsRest:
    def __init__(self, settings: Settings, http: httpx.AsyncClient | None = None):
        self._app_id = settings.meta_app_id.strip()
        self._secret = settings.meta_app_secret.get_secret_value().strip()
        self._config_id = settings.meta_config_id.strip()
        self._scopes = settings.meta_scopes
        self._redirect_uri = settings.meta_ads_callback_url
        version = settings.meta_api_version
        self._host = settings.meta_graph_base_url.rstrip("/")
        self._graph = f"{self._host}/{version}"
        self._dialog = f"{settings.meta_dialog_base_url.rstrip('/')}/{version}/dialog/oauth"
        self._http = http
        self.request_count = 0

    async def _send(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        try:
            if self._http is not None:
                return await self._http.request(method, url, **kwargs)
            async with httpx.AsyncClient(timeout=120) as http:
                return await http.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise MetaError("Could not reach Meta. Please try again.") from exc

    def _proof(self, access_token: str) -> str:
        return hmac.new(self._secret.encode(), access_token.encode(), hashlib.sha256).hexdigest()

    async def _get(self, path_or_url: str, access_token: str, params: dict[str, Any] | None = None):
        self.request_count += 1
        if path_or_url.startswith("http"):
            # A paging "next" link: it already carries the token, proof and cursor (an
            # empty params dict would replace its query string, so pass none).
            resp = await self._send("GET", path_or_url)
        else:
            query = {
                **(params or {}),
                "access_token": access_token,
                "appsecret_proof": self._proof(access_token),
            }
            resp = await self._send("GET", f"{self._graph}/{path_or_url}", params=query)
        if resp.status_code != 200:
            raise _api_error(resp)
        return resp.json()

    # Facebook Login for Business --------------------------------------------

    def authorization_url(self, state: str) -> str:
        params = {
            "client_id": self._app_id,
            "redirect_uri": self._redirect_uri,
            "state": state,
            "response_type": "code",
        }
        if self._config_id:
            # The configuration sets the token type, assets and permissions. The code
            # flow is required for system-user tokens.
            params["config_id"] = self._config_id
            params["override_default_response_type"] = "true"
        else:
            params["scope"] = self._scopes
        return f"{self._dialog}?{urlencode(params)}"

    async def exchange_code(self, code: str) -> MetaGrant:
        resp = await self._send(
            "GET",
            f"{self._graph}/oauth/access_token",
            params={
                "client_id": self._app_id,
                "client_secret": self._secret,
                "redirect_uri": self._redirect_uri,
                "code": code,
            },
        )
        if resp.status_code != 200:
            log.warning("meta code exchange failed", extra={"status": resp.status_code})
            raise MetaError("Meta did not accept the sign-in. Please connect again.")
        token = resp.json().get("access_token")
        if not token:
            raise MetaError("Meta did not return an access token. Please connect again.")
        info = await self._debug_token(token)
        if info.get("type") == "USER" and info.get("expires_at") and self._short_lived(info):
            first, first_info = token, info
            token = await self._long_lived(token)
            info = await self._debug_token(token)
            before, after = _listed_scopes(first_info), _listed_scopes(info)
            if ADS_READ in before and ADS_READ not in after:
                # Never trade a token that can read ads for one that can't.
                log.warning(
                    "meta long-lived token lost ads_read; keeping the first token",
                    extra={"before": sorted(before), "after": sorted(after)},
                )
                token, info = first, first_info
        expires = int(info.get("expires_at") or 0)
        me = await self._get("me", token, {"fields": "id,name"})
        return MetaGrant(
            access_token=token,
            expires_at=datetime.fromtimestamp(expires, UTC) if expires else None,
            user_id=str(me.get("id") or info.get("user_id") or ""),
            name=me.get("name"),
            scopes=await self._granted_scopes(token, info),
            token_type=str(info.get("type") or "USER"),
        )

    async def _granted_scopes(self, token: str, info: dict[str, Any]) -> frozenset[str]:
        """The permissions granted, from debug_token's scopes and granular_scopes. Facebook
        Login for Business can leave those short, so me/permissions is asked as well."""
        scopes = _listed_scopes(info)
        if ADS_READ not in scopes:
            try:
                rows = await self.get_all(token, "me/permissions", {})
            except MetaApiError:
                rows = []
            scopes |= {
                str(r["permission"])
                for r in rows
                if r.get("permission") and r.get("status") == "granted"
            }
            if ADS_READ not in scopes:
                log.warning(
                    "meta grant without ads_read",
                    extra={
                        "scopes": sorted(scopes),
                        "permissions": {str(r.get("permission")): r.get("status") for r in rows},
                        "token_type": info.get("type"),
                    },
                )
        return frozenset(scopes)

    @staticmethod
    def _short_lived(info: dict[str, Any]) -> bool:
        expires = int(info.get("expires_at") or 0)
        return bool(expires) and datetime.fromtimestamp(expires, UTC) - datetime.now(
            UTC
        ) < timedelta(days=7)

    async def _debug_token(self, token: str) -> dict[str, Any]:
        resp = await self._send(
            "GET",
            f"{self._graph}/debug_token",
            params={"input_token": token, "access_token": f"{self._app_id}|{self._secret}"},
        )
        if resp.status_code != 200:
            raise MetaError("Meta could not check the sign-in. Please connect again.")
        data = resp.json().get("data") or {}
        if not data.get("is_valid", True):
            raise MetaReconnectNeeded("Meta says this sign-in is no longer valid. Connect again.")
        return data

    async def _long_lived(self, token: str) -> str:
        resp = await self._send(
            "GET",
            f"{self._graph}/oauth/access_token",
            params={
                "grant_type": "fb_exchange_token",
                "client_id": self._app_id,
                "client_secret": self._secret,
                "fb_exchange_token": token,
            },
        )
        if resp.status_code != 200:
            log.warning("meta long-lived token exchange failed", extra={"status": resp.status_code})
            return token
        return resp.json().get("access_token") or token

    async def revoke(self, access_token: str) -> None:
        """Remove the app's permissions for a user token (system-user tokens are removed
        by the business in its settings; Meta refuses this call for them)."""
        try:
            resp = await self._send(
                "DELETE",
                f"{self._graph}/me/permissions",
                params={"access_token": access_token, "appsecret_proof": self._proof(access_token)},
            )
            if resp.status_code != 200:
                log.info("meta revoke refused", extra={"status": resp.status_code})
        except MetaError:
            log.warning("meta revoke failed; deleting our copy anyway")

    # Marketing API ------------------------------------------------------------

    async def get_all(
        self, access_token: str, path: str, params: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """GET a list edge and follow its paging links."""
        rows: list[dict[str, Any]] = []
        data = await self._get(path, access_token, {"limit": 500, **params})
        while True:
            rows.extend(data.get("data") or [])
            nxt = (data.get("paging") or {}).get("next")
            if not nxt:
                return rows
            if not nxt.startswith(self._host + "/"):
                raise MetaError("Meta returned an unexpected paging link.")
            data = await self._get(nxt, access_token)

    async def ad_accounts(self, access_token: str, scopes: frozenset[str]) -> list[MetaAccount]:
        """Every ad account the login can read: its own, and (with business_management)
        those owned by or shared with its business portfolios."""
        found: dict[int, MetaAccount] = {}

        def add(row: dict[str, Any], via: str, business: dict[str, Any] | None = None) -> None:
            try:
                account_id = int(str(row.get("account_id") or "").strip())
            except ValueError:
                return
            biz = row.get("business") if isinstance(row.get("business"), dict) else business
            account = found.get(account_id)
            if account is None:
                account = MetaAccount(
                    account_id=account_id,
                    name=row.get("name"),
                    currency=row.get("currency"),
                    time_zone=row.get("timezone_name"),
                    status=ACCOUNT_STATUS.get(row.get("account_status"), None),
                )
                found[account_id] = account
            if biz and biz.get("id") and account.business_id is None:
                try:
                    account.business_id = int(biz["id"])
                except (TypeError, ValueError):
                    pass
                account.business_name = biz.get("name")
            account.found_via.add(via)

        for row in await self.get_all(access_token, "me/adaccounts", {"fields": ACCOUNT_FIELDS}):
            add(row, "user")
        if BUSINESS_MANAGEMENT in scopes:
            try:
                businesses = await self.get_all(
                    access_token, "me/businesses", {"fields": "id,name"}
                )
            except MetaApiError as exc:
                if not exc.permission:
                    raise
                businesses = []
            for biz in businesses:
                for edge, via in (("owned_ad_accounts", "owned"), ("client_ad_accounts", "client")):
                    try:
                        rows = await self.get_all(
                            access_token, f"{biz['id']}/{edge}", {"fields": ACCOUNT_FIELDS}
                        )
                    except MetaApiError as exc:
                        if not exc.permission:
                            raise
                        continue
                    for row in rows:
                        add(row, via, biz)
        return sorted(found.values(), key=lambda a: ((a.business_name or ""), a.name or ""))

    async def insights(
        self,
        access_token: str,
        account_id: int,
        params: dict[str, Any],
        since: date,
        until: date,
    ) -> list[dict[str, Any]]:
        """Daily insights rows for a date range. When Meta says the request is too big,
        ask for each half of the range instead (down to single days)."""
        query = {
            "time_range": json.dumps({"since": since.isoformat(), "until": until.isoformat()}),
            "time_increment": 1,
            "use_account_attribution_setting": "true",
            "action_breakdowns": "action_type",
            "filtering": json.dumps(
                [{"field": "ad.effective_status", "operator": "IN", "value": ALL_AD_STATUSES}]
            ),
            **params,
        }
        try:
            return await self.get_all(access_token, f"act_{account_id}/insights", query)
        except MetaApiError as exc:
            if not exc.too_much_data or since >= until:
                raise
        middle = since + (until - since) // 2
        first = await self.insights(access_token, account_id, params, since, middle)
        rest = await self.insights(
            access_token, account_id, params, middle + timedelta(days=1), until
        )
        return [*first, *rest]
