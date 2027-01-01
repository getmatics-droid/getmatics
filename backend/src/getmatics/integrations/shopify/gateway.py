"""HTTP client for Shopify OAuth and the Shopify Admin GraphQL API."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from urllib.parse import urlencode

import httpx

from getmatics.config import Settings

log = logging.getLogger(__name__)

SHOP_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,60}\.myshopify\.com$")


class ShopifyError(Exception):
    """A failure we can explain to the user. ``str(exc)`` is safe to show and store."""

    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


class ReconnectNeeded(ShopifyError):
    """Shopify refused our token: the app was uninstalled or the token expired."""


def normalize_shop(value: str) -> str | None:
    """'My-Store', 'my-store.myshopify.com', 'https://my-store.myshopify.com/admin' or the
    admin link 'admin.shopify.com/store/my-store' -> 'my-store.myshopify.com'.
    None if it is not a myshopify.com address."""
    v = (value or "").strip().lower()
    v = re.sub(r"^https?://", "", v)
    admin = re.match(r"^admin\.shopify\.com/store/([^/?#]+)", v)
    v = admin.group(1) if admin else v.split("/")[0].split("?")[0]
    if v and "." not in v:
        v += ".myshopify.com"
    return v if SHOP_RE.match(v) else None


@dataclass(frozen=True)
class AppKeys:
    client_id: str
    client_secret: str


def parse_store_apps(raw: str) -> dict[str, AppKeys]:
    """'shop.myshopify.com=id:secret, other.myshopify.com=id2:secret2'."""
    apps: dict[str, AppKeys] = {}
    for entry in (raw or "").split(","):
        entry = entry.strip()
        if not entry or "=" not in entry:
            continue
        shop, keys = entry.split("=", 1)
        client_id, _, secret = keys.partition(":")
        shop_n = normalize_shop(shop)
        if shop_n and client_id.strip() and secret.strip():
            apps[shop_n] = AppKeys(client_id.strip(), secret.strip())
    return apps


def app_for(settings: Settings, shop: str) -> AppKeys | None:
    """The Shopify app a store connects through: its own single-store app if listed
    in SHOPIFY_STORE_APPS, otherwise the default app (if configured)."""
    own = parse_store_apps(settings.shopify_store_apps.get_secret_value()).get(shop)
    if own:
        return own
    if settings.shopify_client_id and settings.shopify_client_secret.get_secret_value():
        return AppKeys(
            settings.shopify_client_id, settings.shopify_client_secret.get_secret_value()
        )
    return None


def app_by_client_id(settings: Settings, client_id: str) -> AppKeys | None:
    if client_id == settings.shopify_client_id:
        return AppKeys(client_id, settings.shopify_client_secret.get_secret_value())
    for keys in parse_store_apps(settings.shopify_store_apps.get_secret_value()).values():
        if keys.client_id == client_id:
            return keys
    return None


def verify_hmac(params: dict[str, str], secret: str) -> bool:
    """Shopify signs the redirect's query string with the app's client secret."""
    given = params.get("hmac", "")
    message = "&".join(
        f"{k}={v}" for k, v in sorted(params.items()) if k not in ("hmac", "signature")
    )
    expected = hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()
    return bool(given) and hmac.compare_digest(expected, given)


@dataclass
class Token:
    access_token: str
    scopes: frozenset[str]
    # None: a token that does not expire (older apps).
    expires_at: datetime | None = None
    refresh_token: str | None = None
    refresh_expires_at: datetime | None = None

    def to_json(self) -> str:
        return json.dumps(
            {
                "access_token": self.access_token,
                "scopes": sorted(self.scopes),
                "expires_at": self.expires_at.isoformat() if self.expires_at else None,
                "refresh_token": self.refresh_token,
                "refresh_expires_at": (
                    self.refresh_expires_at.isoformat() if self.refresh_expires_at else None
                ),
            }
        )

    @classmethod
    def from_json(cls, raw: str) -> Token:
        d = json.loads(raw)

        def ts(v):
            return datetime.fromisoformat(v) if v else None

        return cls(
            access_token=d["access_token"],
            scopes=frozenset(d.get("scopes") or []),
            expires_at=ts(d.get("expires_at")),
            refresh_token=d.get("refresh_token"),
            refresh_expires_at=ts(d.get("refresh_expires_at")),
        )

    def needs_refresh(self, now: datetime | None = None) -> bool:
        now = now or datetime.now(UTC)
        return self.expires_at is not None and self.expires_at - timedelta(minutes=5) <= now


def _token_from(body: dict[str, Any], now: datetime | None = None) -> Token:
    now = now or datetime.now(UTC)
    if not isinstance(body.get("access_token"), str):
        raise ShopifyError("Shopify did not return an access token.")
    expires_in = body.get("expires_in")
    refresh_in = body.get("refresh_token_expires_in")
    return Token(
        access_token=body["access_token"],
        scopes=frozenset(s for s in str(body.get("scope", "")).split(",") if s),
        expires_at=now + timedelta(seconds=int(expires_in)) if expires_in else None,
        refresh_token=body.get("refresh_token"),
        refresh_expires_at=now + timedelta(seconds=int(refresh_in)) if refresh_in else None,
    )


@dataclass(frozen=True)
class ShopInfo:
    name: str | None
    currency_code: str | None
    time_zone: str | None
    customers_count: int | None = None


@dataclass(frozen=True)
class BulkStatus:
    id: str
    status: str  # CREATED, RUNNING, COMPLETED, FAILED, CANCELED, EXPIRED, ...
    error_code: str | None
    url: str | None
    object_count: int


class ShopifyGateway(Protocol):
    def authorization_url(self, shop: str, keys: AppKeys, state: str) -> str: ...

    async def exchange_code(self, shop: str, keys: AppKeys, code: str) -> Token: ...

    async def refresh(self, shop: str, keys: AppKeys, refresh_token: str) -> Token: ...

    async def shop_info(self, shop: str, token: str) -> ShopInfo: ...

    async def start_bulk(self, shop: str, token: str, query: str) -> str: ...

    async def bulk_status(self, shop: str, token: str, operation_id: str) -> BulkStatus: ...

    async def download(self, url: str) -> list[dict[str, Any]]: ...

    async def graphql(
        self, shop: str, token: str, query: str, variables: dict[str, Any] | None = None
    ) -> dict[str, Any]: ...


SHOP_QUERY = """
{ shop { name currencyCode ianaTimezone }
  customersCount { count } }
"""

BULK_RUN = """
mutation($q: String!) {
  bulkOperationRunQuery(query: $q) {
    bulkOperation { id status }
    userErrors { field message }
  }
}
"""

BULK_STATUS = """
query($id: ID!) {
  node(id: $id) {
    ... on BulkOperation { id status errorCode objectCount url partialDataUrl }
  }
}
"""


class ShopifyRest:
    """The real client. One instance per process; requests are independent."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        self.settings = settings
        self.client = client or httpx.AsyncClient(timeout=60)

    def authorization_url(self, shop: str, keys: AppKeys, state: str) -> str:
        params = {
            "client_id": keys.client_id,
            "scope": self.settings.shopify_scopes,
            "redirect_uri": self.settings.shopify_callback_url,
            "state": state,
        }
        return f"https://{shop}/admin/oauth/authorize?{urlencode(params)}"

    async def _token_request(self, shop: str, data: dict[str, str]) -> Token:
        try:
            r = await self.client.post(
                f"https://{shop}/admin/oauth/access_token",
                data=data,
                headers={"Accept": "application/json"},
            )
        except httpx.HTTPError as exc:
            raise ShopifyError("Could not reach Shopify. Try again.", retryable=True) from exc
        if r.status_code in (400, 401, 403):
            raise ReconnectNeeded("Shopify refused the connection. Connect the store again.")
        if r.status_code >= 300:
            raise ShopifyError(
                f"Shopify answered {r.status_code}. Try again.", retryable=r.status_code >= 500
            )
        return _token_from(r.json())

    async def exchange_code(self, shop: str, keys: AppKeys, code: str) -> Token:
        return await self._token_request(
            shop,
            {
                "client_id": keys.client_id,
                "client_secret": keys.client_secret,
                "code": code,
                "expiring": "1",
            },
        )

    async def refresh(self, shop: str, keys: AppKeys, refresh_token: str) -> Token:
        return await self._token_request(
            shop,
            {
                "client_id": keys.client_id,
                "client_secret": keys.client_secret,
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            },
        )

    async def graphql(
        self, shop: str, token: str, query: str, variables: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        url = f"https://{shop}/admin/api/{self.settings.shopify_api_version}/graphql.json"
        try:
            r = await self.client.post(
                url,
                json={"query": query, "variables": variables or {}},
                headers={"X-Shopify-Access-Token": token},
            )
        except httpx.HTTPError as exc:
            raise ShopifyError("Could not reach Shopify. Try again.", retryable=True) from exc
        if r.status_code in (401, 402, 403, 404, 423):
            # 401: token revoked/app uninstalled; 402: store frozen; 404/423: store gone/locked.
            raise ReconnectNeeded(
                "Shopify refused access to the store (app removed, or the store is closed "
                "or locked). Connect the store again."
            )
        if r.status_code == 429 or r.status_code >= 500:
            raise ShopifyError("Shopify is busy. Will try again.", retryable=True)
        if r.status_code >= 300:
            raise ShopifyError(f"Shopify answered {r.status_code}.")
        body = r.json()
        errors = body.get("errors")
        if errors:
            codes = {(e.get("extensions") or {}).get("code") for e in errors if isinstance(e, dict)}
            if "THROTTLED" in codes:
                raise ShopifyError("Shopify is busy. Will try again.", retryable=True)
            if "ACCESS_DENIED" in codes:
                raise ShopifyError(
                    "The Shopify app is missing a permission (see the Shopify setup guide)."
                )
            log.warning("shopify graphql errors", extra={"errors": str(errors)[:500]})
            raise ShopifyError("Shopify could not answer the request.")
        return body.get("data") or {}

    async def shop_info(self, shop: str, token: str) -> ShopInfo:
        data = await self.graphql(shop, token, SHOP_QUERY)
        s = data.get("shop") or {}
        count = (data.get("customersCount") or {}).get("count")
        return ShopInfo(s.get("name"), s.get("currencyCode"), s.get("ianaTimezone"), count)

    async def start_bulk(self, shop: str, token: str, query: str) -> str:
        data = await self.graphql(shop, token, BULK_RUN, {"q": query})
        result = data.get("bulkOperationRunQuery") or {}
        errors = result.get("userErrors") or []
        if errors:
            msg = "; ".join(str(e.get("message")) for e in errors)
            # One bulk query at a time per app and store: try again later.
            raise ShopifyError(f"Shopify did not start the export: {msg}", retryable=True)
        op = result.get("bulkOperation") or {}
        if not op.get("id"):
            raise ShopifyError("Shopify did not start the export.", retryable=True)
        return op["id"]

    async def bulk_status(self, shop: str, token: str, operation_id: str) -> BulkStatus:
        data = await self.graphql(shop, token, BULK_STATUS, {"id": operation_id})
        n = data.get("node") or {}
        return BulkStatus(
            id=operation_id,
            status=n.get("status") or "EXPIRED",
            error_code=n.get("errorCode"),
            url=n.get("url"),
            object_count=int(n.get("objectCount") or 0),
        )

    async def download(self, url: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        try:
            async with self.client.stream("GET", url) as r:
                if r.status_code >= 300:
                    raise ShopifyError("Could not download Shopify's export.", retryable=True)
                async for line in r.aiter_lines():
                    if line.strip():
                        rows.append(json.loads(line))
        except httpx.HTTPError as exc:
            raise ShopifyError("Could not download Shopify's export.", retryable=True) from exc
        return rows
