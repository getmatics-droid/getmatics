"""Request rate limits for the public, unauthenticated or token-only endpoints
(OAuth for AI connections, MCP). In memory, per instance: a burst stops at the
instance that receives it. On Cloud Run with several instances the effective limit
is the per-instance limit times the instance count; put Cloud Armor in front for a
global limit when traffic warrants it.

Fixed one-minute windows keyed by client IP (the proxy-resolved address) and, for
bearer-token calls, by a hash of the token.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass

from starlette.types import ASGIApp, Receive, Scope, Send


@dataclass(frozen=True)
class Limit:
    prefix: str  # path prefix it applies to
    per_minute: int
    by: str = "ip"  # "ip" or "token"
    methods: frozenset[str] = frozenset({"POST"})


APP_LIMITS = [
    Limit("/oauth/register", 10),
    Limit("/oauth/token", 60),
    Limit("/oauth/authorize", 30, methods=frozenset({"GET", "POST"})),
    Limit("/oauth/revoke", 30),
    Limit("/auth/password/", 20),
]
MCP_LIMITS = [
    Limit("/mcp", 120, by="token", methods=frozenset({"GET", "POST", "DELETE"})),
    Limit("/mcp", 300, methods=frozenset({"GET", "POST", "DELETE"})),
]


class RateLimitMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        limits: list[Limit],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.app = app
        self.limits = limits
        self.clock = clock
        self._counts: dict[tuple, int] = {}
        self._window = -1

    def _key(self, limit: Limit, scope: Scope) -> str | None:
        if limit.by == "token":
            for name, value in scope.get("headers") or []:
                if name == b"authorization" and value[:7].lower() == b"bearer ":
                    return hashlib.sha256(value[7:]).hexdigest()[:32]
            return None  # no token: the IP limit covers it
        client = scope.get("client")
        return client[0] if client else "unknown"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        window = int(self.clock() // 60)
        if window != self._window:
            self._window, self._counts = window, {}
        path, method = scope.get("path", ""), scope.get("method", "GET")
        for i, limit in enumerate(self.limits):
            if not path.startswith(limit.prefix) or method not in limit.methods:
                continue
            key = self._key(limit, scope)
            if key is None:
                continue
            count = self._counts.get((i, key), 0) + 1
            self._counts[(i, key)] = count
            if count > limit.per_minute:
                retry = 60 - int(self.clock() % 60)
                body = json.dumps(
                    {
                        "error": "rate_limited",
                        "error_description": "Too many requests. Try again shortly.",
                    }
                ).encode()
                await send(
                    {
                        "type": "http.response.start",
                        "status": 429,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"retry-after", str(retry).encode()),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)


class Attempts:
    """Counts tries per key (an email address, say) over a sliding window, for what the
    per-IP limit cannot see: many addresses guessing one account. In memory, per instance."""

    def __init__(self, seconds: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.seconds = seconds
        self.clock = clock
        self._tries: dict[str, list[float]] = {}

    def count(self, key: str) -> int:
        since = self.clock() - self.seconds
        recent = [t for t in self._tries.get(key, ()) if t > since]
        if recent:
            self._tries[key] = recent
        else:
            self._tries.pop(key, None)
        return len(recent)

    def add(self, key: str) -> None:
        if len(self._tries) >= 10_000:
            for old in list(self._tries):
                self.count(old)  # drops the keys with nothing recent
        self._tries.setdefault(key, []).append(self.clock())

    def clear(self, key: str) -> None:
        self._tries.pop(key, None)
