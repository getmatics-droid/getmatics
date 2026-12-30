"""Google Analytics and Search Console sync: one small step per source per visit.

The sync loop visits every source every 30 seconds. Each visit does at most one of:

  refresh   re-read the most recent days (GA4: 4 days, Search Console: 10 days,
            since both keep revising recent figures), every 6 hours
  history   import the next older chunk (GA4: 90 days, Search Console: 30 days),
            newest first, until the chosen history is complete

Each step deletes the source's rows for its date range and writes what Google
returned, so pages or queries that dropped out do not linger.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert

from getmatics.billing import plans
from getmatics.db import system_session
from getmatics.integrations import crypto
from getmatics.integrations.google_ads.gateway import GoogleError, ReconnectNeeded
from getmatics.integrations.google_web import models as m
from getmatics.integrations.google_web.gateway import GoogleWebGateway, WebApiError
from getmatics.integrations.google_web.service import mark_reconnect
from getmatics.integrations.models import Integration, IntegrationCredential, IntegrationStatus
from getmatics.sync.dates import account_today, add_months
from getmatics.tenancy.models import Workspace

log = logging.getLogger(__name__)

REFRESH_EVERY = timedelta(hours=6)
RETRY_AFTER = timedelta(minutes=15)
RECENT_DAYS = {"ga4": 4, "gsc": 10}
CHUNK_DAYS = {"ga4": 90, "gsc": 30}
GSC_OLDEST_DAYS = 480  # Search Console keeps about 16 months
GSC_MAX_ROWS = 100_000  # per dimension (query, page) and step
BATCH = 4000

_GA_METRICS = ["sessions", "engagedSessions", "newUsers", "keyEvents", "transactions"]
_GA_COLUMNS = {
    "sessions": "sessions",
    "engagedSessions": "engaged_sessions",
    "newUsers": "new_users",
    "keyEvents": "key_events",
    "transactions": "transactions",
    "purchaseRevenue": "revenue",
}


def _int(v: Any) -> int:
    try:
        return int(float(v or 0))
    except (TypeError, ValueError):
        return 0


def _dec(v: Any) -> Decimal:
    try:
        return Decimal(str(v or 0)).quantize(Decimal("0.01"))
    except InvalidOperation:
        return Decimal(0)


def _ga_day(v: str) -> date:
    return date(int(v[:4]), int(v[4:6]), int(v[6:8]))


def _ga_values(row: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for api, col in _GA_COLUMNS.items():
        out[col] = _dec(row.get(api)) if col in ("key_events", "revenue") else _int(row.get(api))
    return out


def _report(start: date, end: date, dims: list[str], metrics: list[str]) -> dict[str, Any]:
    return {
        "dateRanges": [{"startDate": start.isoformat(), "endDate": end.isoformat()}],
        "dimensions": [{"name": d} for d in dims],
        "metrics": [{"name": x} for x in metrics],
    }


def parse_ga(
    totals: list[dict], channels: list[dict], pages: list[dict]
) -> dict[str, list[dict[str, Any]]]:
    daily = [
        {
            "day": _ga_day(r["date"]),
            **_ga_values(r),
            "total_users": _int(r.get("totalUsers")),
            "page_views": _int(r.get("screenPageViews")),
            "engagement_seconds": float(r.get("userEngagementDuration") or 0),
        }
        for r in totals
    ]
    by_channel: dict[tuple, dict[str, Any]] = {}
    for r in channels:
        key = (
            _ga_day(r["date"]),
            r.get("sessionDefaultChannelGroup") or "(not set)",
            r.get("sessionSourceMedium") or "(not set)",
        )
        by_channel[key] = {"day": key[0], "channel": key[1], "source_medium": key[2]} | (
            _ga_values(r)
        )
    by_page: dict[tuple, dict[str, Any]] = {}
    for r in pages:
        key = (_ga_day(r["date"]), r.get("landingPage") or "(not set)")
        by_page[key] = {"day": key[0], "page": key[1]} | _ga_values(r)
    return {
        "ga_daily": daily,
        "ga_channel_daily": list(by_channel.values()),
        "ga_page_daily": list(by_page.values()),
    }


def _gsc_values(r: dict[str, Any]) -> dict[str, Any]:
    impressions = _int(r.get("impressions"))
    return {
        "clicks": _int(r.get("clicks")),
        "impressions": impressions,
        "position_sum": float(r.get("position") or 0) * impressions,
    }


def parse_gsc(
    totals: list[dict], queries: list[dict], pages: list[dict]
) -> dict[str, list[dict[str, Any]]]:
    def keyed(rows: list[dict], name: str) -> list[dict[str, Any]]:
        out: dict[tuple, dict[str, Any]] = {}
        for r in rows:
            keys = r.get("keys") or []
            if len(keys) < 2:
                continue
            k = (date.fromisoformat(keys[0]), str(keys[1]))
            out[k] = {"day": k[0], name: k[1]} | _gsc_values(r)
        return list(out.values())

    return {
        "gsc_daily": [
            {"day": date.fromisoformat(r["keys"][0])} | _gsc_values(r)
            for r in totals
            if r.get("keys")
        ],
        "gsc_query_daily": keyed(queries, "query"),
        "gsc_page_daily": keyed(pages, "page"),
    }


async def fetch(
    gateway: GoogleWebGateway, token: str, source: m.WebSource, start: date, end: date
) -> dict[str, list[dict[str, Any]]]:
    if source.kind == "ga4":
        pid = source.external_id
        totals = await gateway.ga_report(
            token,
            pid,
            _report(
                start,
                end,
                ["date"],
                [
                    *_GA_METRICS,
                    "purchaseRevenue",
                    "totalUsers",
                    "screenPageViews",
                    "userEngagementDuration",
                ],
            ),
        )
        channels = await gateway.ga_report(
            token,
            pid,
            _report(
                start,
                end,
                ["date", "sessionDefaultChannelGroup", "sessionSourceMedium"],
                [*_GA_METRICS, "purchaseRevenue"],
            ),
        )
        pages = await gateway.ga_report(
            token,
            pid,
            _report(start, end, ["date", "landingPage"], [*_GA_METRICS, "purchaseRevenue"]),
        )
        return parse_ga(totals, channels, pages)

    def body(dims: list[str]) -> dict[str, Any]:
        return {
            "startDate": start.isoformat(),
            "endDate": end.isoformat(),
            "dimensions": dims,
            "type": "web",
            "dataState": "all",  # include the latest (still changing) days
        }

    site = source.external_id
    totals = await gateway.gsc_query(token, site, body(["date"]), 1000)
    queries = await gateway.gsc_query(token, site, body(["date", "query"]), GSC_MAX_ROWS)
    pages = await gateway.gsc_query(token, site, body(["date", "page"]), GSC_MAX_ROWS)
    return parse_gsc(totals, queries, pages)


async def write(source: m.WebSource, start: date, end: date, data: dict[str, list]) -> int:
    tables = m.GA_TABLES if source.kind == "ga4" else m.GSC_TABLES
    async with system_session() as s:
        for t in tables:
            await s.execute(
                delete(t).where(t.c.source_id == source.id, t.c.day >= start, t.c.day <= end)
            )
            rows = [
                {**r, "workspace_id": source.workspace_id, "source_id": source.id}
                for r in data.get(t.name, [])
            ]
            for i in range(0, len(rows), BATCH):
                await s.execute(insert(t).values(rows[i : i + BATCH]))
    return sum(len(v) for v in data.values())


def history_start(source: m.WebSource, today: date) -> date:
    start = add_months(today, -source.history_months)
    if source.kind == "gsc":
        start = max(start, today - timedelta(days=GSC_OLDEST_DAYS))
    return start


async def _load(source_id: uuid.UUID):
    async with system_session() as s:
        return (
            await s.execute(
                select(m.WebSource, Integration, IntegrationCredential)
                .join(Integration, Integration.id == m.WebSource.integration_id)
                .outerjoin(
                    IntegrationCredential, IntegrationCredential.integration_id == Integration.id
                )
                .where(m.WebSource.id == source_id)
            )
        ).first()


async def _save(source_id: uuid.UUID, **values: Any) -> None:
    async with system_session() as s:
        await s.execute(update(m.WebSource).where(m.WebSource.id == source_id).values(**values))


async def sync_source(
    gateway: GoogleWebGateway, source_id: uuid.UUID, now: datetime | None = None
) -> str:
    """One step for one source. Returns what happened (for logs and tests)."""
    now = now or datetime.now(UTC)
    loaded = await _load(source_id)
    if loaded is None:
        return "missing"
    source, integration, credential = loaded
    if integration.status != IntegrationStatus.CONNECTED or credential is None:
        return "not_connected"
    today = account_today(source.time_zone, now)
    hs = history_start(source, today)
    refresh_due = source.synced_at is None or now - source.synced_at >= REFRESH_EVERY
    if not refresh_due and (source.history_done or source.last_error):
        return "idle"
    try:
        token = await gateway.access_token(crypto.decrypt(credential.refresh_token_encrypted))
        if refresh_due:
            start, end = today - timedelta(days=RECENT_DAYS[source.kind] - 1), today
            n = await write(source, start, end, await fetch(gateway, token, source, start, end))
            first = min(source.history_from or start, start)
            await _save(
                source.id,
                synced_at=now,
                last_error=None,
                history_from=first,
                history_done=source.history_done or first <= hs,
            )
            return f"refreshed:{n}"
        end = (source.history_from or today) - timedelta(days=1)
        if end < hs:
            await _save(source.id, history_done=True)
            return "idle"
        start = max(hs, end - timedelta(days=CHUNK_DAYS[source.kind] - 1))
        n = await write(source, start, end, await fetch(gateway, token, source, start, end))
        await _save(source.id, history_from=start, history_done=start <= hs)
        return f"history:{n}"
    except ReconnectNeeded as exc:
        await mark_reconnect(integration.id, str(exc))
        await _save(source.id, last_error=str(exc))
        return "reconnect"
    except GoogleError as exc:
        # Try again after a short wait (the refresh step clears the error).
        retry_at = now - REFRESH_EVERY + RETRY_AFTER
        await _save(source.id, last_error=str(exc), synced_at=retry_at)
        if isinstance(exc, WebApiError) and exc.http_status == 403:
            log.warning("google web source refused", extra={"source_id": str(source.id)})
        return "error"


async def active_source_ids() -> list[uuid.UUID]:
    async with system_session() as s:
        rows = await s.scalars(
            select(m.WebSource)
            .join(Integration, Integration.id == m.WebSource.integration_id)
            .join(Workspace, Workspace.id == m.WebSource.workspace_id)
            .where(
                Integration.status == IntegrationStatus.CONNECTED,
                Workspace.archived_at.is_(None),
            )
        )
        return [x.id for x in await plans.unlocked(s, list(rows))]


async def run_all(gateway: GoogleWebGateway) -> dict[str, str]:
    """One step for every source whose login is connected."""
    results = {}
    for source_id in await active_source_ids():
        key = str(source_id)
        try:
            results[key] = await sync_source(gateway, source_id)
        except Exception:  # noqa: BLE001 - one source's failure must not stop the others
            log.exception("google web sync step failed", extra={"source_id": key})
            results[key] = "crashed"
            continue
        if results[key] != "idle":
            log.info("google web sync step", extra={"source_id": key, "result": results[key]})
    return results
