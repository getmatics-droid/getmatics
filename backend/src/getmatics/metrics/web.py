"""Website traffic (Google Analytics 4) and organic search (Google Search Console).

Definitions (shown in the portal and given to ChatGPT and Claude):
  sessions            visits to the site, as GA4 counts them
  engaged sessions    sessions that lasted 10 seconds or more, had a key event or
                      viewed 2 or more pages (GA4's definition)
  engagement rate     engaged sessions / sessions
  new users           people who visited for the first time in the period
  page views          pages and app screens viewed
  key events          the GA4 events marked as key events (formerly "conversions");
                      what they mean depends on the property's set-up
  transactions, revenue   GA4 ecommerce purchases and purchase revenue, if the site
                      sends ecommerce events (store sales from Shopify are separate
                      and are the verified figure)
  channel             GA4's default channel group of the session (Organic Search,
                      Paid Search, Direct, ...)
  clicks, impressions  Google Search results clicked / shown (Search Console, web
                      search only)
  CTR                 clicks / impressions
  average position    impression-weighted average of the site's top position in
                      Google results (1 = first)

GA4 dates are in the property's time zone; Search Console dates are Pacific Time.
Search Console figures for the last 2-3 days are preliminary. Queries and pages
leave out anonymised queries, so they add up to less than the site total.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

GA_SOURCE = "Google Analytics 4 (as reported by the property)"
GSC_SOURCE = "Google Search Console (Google web search results)"


def previous_period(start: date, end: date) -> tuple[date, date]:
    days = (end - start).days + 1
    return start - timedelta(days=days), start - timedelta(days=1)


def _ratio(a: Any, b: Any, places: int = 4) -> float | None:
    if a is None or not b:
        return None
    return round(float(a) / float(b), places)


async def sources(session: AsyncSession, workspace_id: uuid.UUID, kind: str | None = None):
    rows = await session.execute(
        text(
            """
            SELECT s.id, s.kind, s.external_id, s.name, s.account_name, s.currency_code,
                   s.time_zone, s.history_done, s.history_from, s.synced_at, i.status
            FROM web_sources s JOIN integrations i ON i.id = s.integration_id
            WHERE s.workspace_id = :ws AND (CAST(:kind AS TEXT) IS NULL OR s.kind = :kind)
            ORDER BY s.created_at
            """
        ),
        {"ws": workspace_id, "kind": kind},
    )
    return [dict(r._mapping) for r in rows]


def _source_info(s: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": s["name"] or s["external_id"],
        "status": s["status"],
        "history_complete": s["history_done"],
        "imported_from": s["history_from"],
        "last_synced_at": s["synced_at"],
    }


_GA_SUM = """
  COALESCE(SUM(sessions), 0) AS sessions,
  COALESCE(SUM(engaged_sessions), 0) AS engaged_sessions,
  COALESCE(SUM(new_users), 0) AS new_users,
  COALESCE(SUM(key_events), 0) AS key_events,
  COALESCE(SUM(transactions), 0) AS transactions,
  COALESCE(SUM(revenue), 0) AS revenue
"""


def _ga_derive(r: dict[str, Any]) -> dict[str, Any]:
    r = {k: (float(v) if isinstance(v, Decimal) else v) for k, v in r.items()}
    r["engagement_rate"] = _ratio(r.get("engaged_sessions"), r.get("sessions"))
    r["key_events_per_session"] = _ratio(r.get("key_events"), r.get("sessions"))
    return r


async def _ga_totals(s: AsyncSession, sid: uuid.UUID, start: date, end: date) -> dict[str, Any]:
    row = (
        await s.execute(
            text(
                f"""
                SELECT {_GA_SUM}, COALESCE(SUM(page_views), 0) AS page_views,
                       COALESCE(SUM(engagement_seconds), 0) AS engagement_seconds,
                       COUNT(*) AS days
                FROM ga_daily WHERE source_id = :sid AND day BETWEEN :a AND :b
                """
            ),
            {"sid": sid, "a": start, "b": end},
        )
    ).one()
    out = _ga_derive(dict(row._mapping))
    out["avg_engagement_seconds_per_session"] = _ratio(
        out.pop("engagement_seconds"), out["sessions"], 1
    )
    return out


async def _ga_group(
    s: AsyncSession, sid: uuid.UUID, start: date, end: date, table: str, col: str, limit: int
) -> list[dict[str, Any]]:
    rows = await s.execute(
        text(
            f"""
            SELECT {col} AS name, {_GA_SUM}
            FROM {table} WHERE source_id = :sid AND day BETWEEN :a AND :b
            GROUP BY {col} ORDER BY sessions DESC, name LIMIT :n
            """
        ),
        {"sid": sid, "a": start, "b": end, "n": limit},
    )
    return [_ga_derive(dict(r._mapping)) for r in rows]


async def analytics(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    start: date,
    end: date,
    include_daily: bool = True,
    limit: int = 10,
) -> dict[str, Any]:
    """GA4 figures per property (never added across properties: different sites,
    possibly different currencies)."""
    prev_start, prev_end = previous_period(start, end)
    props = []
    for p in await sources(session, workspace_id, "ga4"):
        entry = _source_info(p) | {
            "property_id": p["external_id"],
            "account_name": p["account_name"],
            "currency": p["currency_code"],
            "time_zone": p["time_zone"],
            "totals": await _ga_totals(session, p["id"], start, end),
            "previous": await _ga_totals(session, p["id"], prev_start, prev_end),
            "channels": await _ga_group(
                session, p["id"], start, end, "ga_channel_daily", "channel", 20
            ),
            "sources": await _ga_group(
                session, p["id"], start, end, "ga_channel_daily", "source_medium", limit
            ),
            "landing_pages": await _ga_group(
                session, p["id"], start, end, "ga_page_daily", "page", limit
            ),
        }
        if include_daily:
            rows = await session.execute(
                text(
                    """
                    SELECT day, sessions, engaged_sessions, total_users, new_users,
                           key_events, revenue
                    FROM ga_daily WHERE source_id = :sid AND day BETWEEN :a AND :b
                    ORDER BY day
                    """
                ),
                {"sid": p["id"], "a": start, "b": end},
            )
            entry["daily"] = [_ga_derive(dict(r._mapping)) for r in rows]
        props.append(entry)
    return {"source": GA_SOURCE, "connected": bool(props), "properties": props}


_GSC_SUM = """
  COALESCE(SUM(clicks), 0) AS clicks,
  COALESCE(SUM(impressions), 0) AS impressions,
  COALESCE(SUM(position_sum), 0) AS position_sum
"""


def _gsc_derive(r: dict[str, Any]) -> dict[str, Any]:
    r = dict(r)
    r["ctr"] = _ratio(r["clicks"], r["impressions"])
    r["position"] = _ratio(r.pop("position_sum"), r["impressions"], 1)
    return r


async def _gsc_totals(s: AsyncSession, sid: uuid.UUID, start: date, end: date) -> dict[str, Any]:
    row = (
        await s.execute(
            text(
                f"SELECT {_GSC_SUM}, COUNT(*) AS days FROM gsc_daily "
                "WHERE source_id = :sid AND day BETWEEN :a AND :b"
            ),
            {"sid": sid, "a": start, "b": end},
        )
    ).one()
    return _gsc_derive(row._mapping)


async def _gsc_group(
    s: AsyncSession,
    sid: uuid.UUID,
    start: date,
    end: date,
    table: str,
    col: str,
    limit: int,
    sort: str = "clicks",
) -> list[dict[str, Any]]:
    order = {"clicks": "clicks DESC, impressions DESC", "impressions": "impressions DESC"}[sort]
    rows = await s.execute(
        text(
            f"""
            SELECT {col} AS name, {_GSC_SUM}
            FROM {table} WHERE source_id = :sid AND day BETWEEN :a AND :b
            GROUP BY {col} ORDER BY {order}, name LIMIT :n
            """
        ),
        {"sid": sid, "a": start, "b": end, "n": limit},
    )
    return [_gsc_derive(r._mapping) for r in rows]


async def search(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    start: date,
    end: date,
    include_daily: bool = True,
    limit: int = 10,
    sort: str = "clicks",
) -> dict[str, Any]:
    """Search Console figures per site. Its data is 2-3 days behind, so when the end of
    the period has no data yet, ``previous`` covers the same number of days as the days
    that do (otherwise every recent period would look like a drop)."""
    prev_start, prev_end = previous_period(start, end)
    sites = []
    for p in await sources(session, workspace_id, "gsc"):
        latest = await session.scalar(
            text("SELECT MAX(day) FROM gsc_daily WHERE source_id = :sid AND impressions > 0"),
            {"sid": p["id"]},
        )
        compared_to = prev_end
        if latest and start <= latest < end:
            compared_to = prev_start + (latest - start)
        entry = _source_info(p) | {
            "site_url": p["external_id"],
            "latest_day_with_data": latest,
            "totals": await _gsc_totals(session, p["id"], start, end),
            "previous": await _gsc_totals(session, p["id"], prev_start, compared_to),
            "previous_end": compared_to,
            "queries": await _gsc_group(
                session, p["id"], start, end, "gsc_query_daily", "query", limit, sort
            ),
            "pages": await _gsc_group(
                session, p["id"], start, end, "gsc_page_daily", "page", limit, sort
            ),
        }
        if include_daily:
            rows = await session.execute(
                text(
                    """
                    SELECT day, clicks, impressions, position_sum FROM gsc_daily
                    WHERE source_id = :sid AND day BETWEEN :a AND :b ORDER BY day
                    """
                ),
                {"sid": p["id"], "a": start, "b": end},
            )
            entry["daily"] = [_gsc_derive(r._mapping) for r in rows]
        sites.append(entry)
    return {"source": GSC_SOURCE, "connected": bool(sites), "sites": sites}


def warnings(ga: dict[str, Any], gsc: dict[str, Any], end: date) -> list[str]:
    out = []
    for p in ga["properties"]:
        if not p["history_complete"]:
            out.append(f"{p['name']}: Google Analytics history is still importing.")
        if p["status"] != "connected":
            out.append(f"{p['name']}: the Google Analytics login needs reconnecting.")
    for site in gsc["sites"]:
        if not site["history_complete"]:
            out.append(f"{site['name']}: Search Console history is still importing.")
        if site["status"] != "connected":
            out.append(f"{site['name']}: the Search Console login needs reconnecting.")
        latest = site["latest_day_with_data"]
        if latest and latest < end:
            out.append(
                f"{site['name']}: Search Console has data up to {latest.isoformat()} "
                "(it is usually 2-3 days behind); later days are missing, not zero, "
                "and changes compare the same number of days."
            )
    if gsc["sites"]:
        out.append(
            "Search Console queries and pages leave out anonymised queries, so they add up "
            "to less than the site totals."
        )
    return out


def envelope(start: date, end: date) -> dict[str, Any]:
    prev = previous_period(start, end)
    return {
        "period": {"start": start, "end": end},
        "previous_period": {"start": prev[0], "end": prev[1]},
    }


async def summary(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    start: date,
    end: date,
    include_daily: bool = True,
    limit: int = 10,
) -> dict[str, Any]:
    """Everything the portal's Website view, Overview and AI apps need."""
    ga = await analytics(session, workspace_id, start, end, include_daily, limit)
    gsc = await search(session, workspace_id, start, end, include_daily, limit)
    return envelope(start, end) | {
        "analytics": ga,
        "search": gsc,
        "warnings": warnings(ga, gsc, end),
    }
