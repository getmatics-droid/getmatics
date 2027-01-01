"""HTTP client for the Stripe API: only what plans need. Card details never reach us;
people pay and manage cards on pages hosted by Stripe."""

from __future__ import annotations

import hashlib
import hmac
import logging
import time
from typing import Any

import httpx

from getmatics.config import Settings

log = logging.getLogger(__name__)

API_VERSION = "2026-11-18.endive"
WEBHOOK_TOLERANCE_SECONDS = 300

# The one paid plan, per workspace. The setup command creates these prices in Stripe and
# the app finds them there by lookup key.
CURRENCY = "usd"
PRICES = {"month": 1999, "year": 17988}  # cents per billing period
LOOKUP_KEYS = {"month": "getmatics_pro_monthly", "year": "getmatics_pro_annual"}
APP = {"app": "getmatics"}  # marks our objects, the Stripe account may serve other products


class StripeError(Exception):
    """``str(exc)`` is safe to show. Details are in the log."""


def form(value: Any, prefix: str = "") -> dict[str, str]:
    """Stripe's form encoding: {"a": [{"b": 1}]} -> {"a[0][b]": "1"}."""
    if isinstance(value, dict):
        items = value.items()
    elif isinstance(value, list):
        items = enumerate(value)
    else:
        text = str(value).lower() if isinstance(value, bool) else str(value)
        return {prefix: text}
    out: dict[str, str] = {}
    for k, v in items:
        if v is not None:
            out.update(form(v, f"{prefix}[{k}]" if prefix else str(k)))
    return out


def verify_signature(body: bytes, header: str, secret: str, now: float | None = None) -> bool:
    """https://docs.stripe.com/webhooks?verify=verify-manually"""
    parts = [p.split("=", 1) for p in header.split(",") if "=" in p]
    stamp = next((v for k, v in parts if k.strip() == "t"), "")
    given = [v for k, v in parts if k.strip() == "v1"]
    if not secret or not stamp.isdigit():
        return False
    if abs((now or time.time()) - int(stamp)) > WEBHOOK_TOLERANCE_SECONDS:
        return False
    expected = hmac.new(secret.encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected.encode(), g.encode()) for g in given)


class StripeGateway:
    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        self.settings = settings
        self.client = client or httpx.AsyncClient(timeout=30)
        self._prices: dict[str, str] | None = None
        self._portal: str | None = None

    async def request(self, method: str, path: str, params: dict | None = None) -> dict[str, Any]:
        key = self.settings.stripe_secret_key.get_secret_value().strip()
        data = form(params or {})
        try:
            res = await self.client.request(
                method,
                f"{self.settings.stripe_api_base_url}/v1/{path}",
                params=data if method == "GET" else None,
                data=data if method != "GET" else None,
                headers={
                    "Authorization": f"Bearer {key}",
                    "Stripe-Version": API_VERSION,
                    "Content-Type": "application/x-www-form-urlencoded",
                },
            )
        except httpx.HTTPError as exc:
            log.warning("stripe unreachable", extra={"path": path, "error": type(exc).__name__})
            raise StripeError("Stripe could not be reached. Try again in a minute.") from exc
        if res.status_code >= 400:
            try:
                err = res.json().get("error") or {}
            except ValueError:
                err = {}
            log.error(
                "stripe refused a request",
                extra={
                    "path": path,
                    "status": res.status_code,
                    "stripe_code": err.get("code"),
                    "stripe_message": err.get("message"),
                    "request_id": res.headers.get("Request-Id"),
                },
            )
            raise StripeError("Stripe could not complete this. Try again in a minute.")
        return res.json()

    async def get(self, path: str, **params: Any) -> dict[str, Any]:
        return await self.request("GET", path, params)

    async def post(self, path: str, **params: Any) -> dict[str, Any]:
        return await self.request("POST", path, params)

    async def get_all(self, path: str, **params: Any) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        while True:
            page = await self.get(path, limit=100, **params)
            out += page["data"]
            if not page.get("has_more") or not page["data"]:
                return out
            params["starting_after"] = page["data"][-1]["id"]

    async def price_ids(self) -> dict[str, str]:
        """{"month": price id, "year": price id}, as created by the setup command."""
        if self._prices is None:
            rows = await self.get("prices", active=True, lookup_keys=list(LOOKUP_KEYS.values()))
            found = {p["lookup_key"]: p["id"] for p in rows["data"]}
            if set(LOOKUP_KEYS.values()) - set(found):
                log.error("stripe prices are missing: run python -m getmatics.billing setup")
                raise StripeError("Payments are not ready yet. Try again later.")
            self._prices = {i: found[k] for i, k in LOOKUP_KEYS.items()}
        return self._prices

    async def portal_configuration(self) -> str:
        if self._portal is None:
            rows = await self.get_all("billing_portal/configurations", active=True)
            ours = [c for c in rows if (c.get("metadata") or {}).get("app") == APP["app"]]
            if not ours:
                log.error("stripe portal is missing: run python -m getmatics.billing setup")
                raise StripeError("Payments are not ready yet. Try again later.")
            self._portal = ours[0]["id"]
        return self._portal
