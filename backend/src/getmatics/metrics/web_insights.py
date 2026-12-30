"""Website data (Google Analytics 4, Search Console) in the summaries and answers.

  gather(...)     the website figures insights.build needs, as plain values
  diagnose(...)   why store sales changed: fewer or more visits, fewer or more orders
                  per visit, or smaller or bigger orders
  answer(...)     the built-in answers to website questions

Why sales changed. Net sales = visits x orders per visit x net sales per order, so a
change in sales splits exactly into the change of each part (a logarithmic split: each
part's share is the change in sales x ln(part's ratio) / ln(sales ratio)). It says
which part moved, not what caused it to move. It is only worked out when both sides
can be compared: one store and one GA4 property, both periods imported and measured,
enough orders, and orders that mostly come from the online store. Otherwise the reason
it can't be worked out is given instead.

No model call is involved, and none of these figures may go to one: getmatics uses
Gemini's free tier, where Google may use what is sent to improve its products and
people may read it, which Google's API Services User Data Policy (Limited Use) does
not allow for data read with the Analytics and Search Console scopes. See ask.py.
"""

from __future__ import annotations

import math
import re
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.metrics import sales, web

GA, GSC = "google_analytics", "search_console"

MIN_ORDERS = 30  # in the larger of the two periods, for a reason to be given
MIN_CHANGE_PCT = 5.0  # smaller changes in sales are "about the same"
MIN_DAYS_MEASURED = 0.9  # days with visits / days in the period
MAX_IMPORT_GAP = 0.02  # time since the last import / length of the period
MIN_ONLINE_SHARE = 0.8  # orders placed in the online store / all orders
MAIN_SHARE = 0.6  # one part explains "most" of a change from 60% of it
SEARCH_MIN_DAYS = 7  # Search Console days needed to compare two periods

# --- gathering --------------------------------------------------------------------


def _day_end(day: date, tz: str | None) -> datetime:
    """The moment the day ends in the property's time zone."""
    try:
        zone: Any = ZoneInfo(tz) if tz else UTC
    except (ZoneInfoNotFoundError, ValueError):
        zone = UTC
    return datetime.combine(day + timedelta(days=1), datetime.min.time(), zone)


def _ga_not_comparable(
    p: dict[str, Any], start: date, end: date, prev_start: date, now: datetime
) -> str | None:
    """Why this property's two periods can't be compared (None: they can)."""
    days = (end - start).days + 1
    if p["imported_from"] is None or p["imported_from"] > prev_start:
        return f"Google Analytics is imported only from {p['imported_from'] or 'later'}"
    # The Sales page's periods include today, and imports run every few hours: visits
    # may miss the last hours, as long as those are a tiny part of the period.
    due, synced = min(now, _day_end(end, p["time_zone"])), p["last_synced_at"]
    if synced is None or due - synced > MAX_IMPORT_GAP * timedelta(days=days):
        return "Google Analytics has not imported the whole period yet"
    for label, t in (("this period", p["totals"]), ("the period before", p["previous"])):
        if days - t["days"] > max(1 if days >= 7 else 0, (1 - MIN_DAYS_MEASURED) * days):
            return (
                f"Google Analytics recorded no visits on {days - t['days']} of {days} days in "
                f"{label}, so its tag may have been missing"
            )
    return None


async def _online_share(session: AsyncSession, ws: uuid.UUID, a: date, b: date) -> float | None:
    """Share of orders placed in the online store (not point of sale, drafts or other
    channels, which have no website visit)."""
    row = (
        await session.execute(
            text(
                """
                SELECT count(*) AS n,
                       count(*) FILTER (WHERE coalesce(lower(source_name), 'web') = 'web') AS web
                FROM shop_orders o
                WHERE o.workspace_id = :ws AND o.cancelled_at IS NULL
                  AND (NOT o.test OR o.store_id IN
                       (SELECT id FROM shopify_stores WHERE include_test_orders))
                  AND o.order_date BETWEEN :a AND :b
                """
            ),
            {"ws": ws, "a": a, "b": b},
        )
    ).one()
    return row.web / row.n if row.n else None


async def gather(
    session: AsyncSession, workspace_id: uuid.UUID, start: date, end: date
) -> dict[str, Any] | None:
    """The busiest property and site of the workspace (properties and sites are never
    added together), and whether they can explain the store's sales. None when neither
    Google Analytics nor Search Console is connected."""
    prev_start, prev_end = web.previous_period(start, end)
    ga = await web.analytics(session, workspace_id, start, end, include_daily=False)
    gsc = await web.search(session, workspace_id, start, end, include_daily=False)
    if not ga["properties"] and not gsc["sites"]:
        return None
    out: dict[str, Any] = {
        "ga": None,
        "gsc": None,
        "properties": len(ga["properties"]),
        "sites": len(gsc["sites"]),
        "not_explained": None,
    }
    if ga["properties"]:
        p = max(ga["properties"], key=lambda x: x["totals"]["sessions"])
        sid = next(
            s["id"]
            for s in await web.sources(session, workspace_id, "ga4")
            if s["external_id"] == p["property_id"]
        )
        before = {
            c["name"]: c["sessions"]
            for c in await web._ga_group(
                session, sid, prev_start, prev_end, "ga_channel_daily", "channel", 50
            )
        }
        now = {c["name"]: c for c in p["channels"]}
        out["ga"] = {
            "name": p["name"],
            "currency": p["currency"],
            "totals": p["totals"],
            "previous": p["previous"],
            "channels": [
                {
                    "name": n,
                    "sessions": now[n]["sessions"] if n in now else 0,
                    "previous_sessions": before.get(n, 0),
                    "transactions": now[n]["transactions"] if n in now else 0,
                    "revenue": now[n]["revenue"] if n in now else 0.0,
                }
                for n in [*now, *(n for n in before if n not in now)]
            ],
            "landing_pages": p["landing_pages"][:8],
            "not_comparable": _ga_not_comparable(p, start, end, prev_start, datetime.now(UTC)),
        }
    if gsc["sites"]:
        s = max(gsc["sites"], key=lambda x: x["totals"]["clicks"])
        latest = s["latest_day_with_data"]
        last = min(end, latest) if latest else None
        why = None
        if s["imported_from"] is None or s["imported_from"] > prev_start:
            why = f"Search Console is imported only from {s['imported_from'] or 'later'}"
        elif last is None or (last - start).days + 1 < SEARCH_MIN_DAYS:
            why = "Search Console has too few days in this period yet"
        out["gsc"] = {
            "name": s["name"],
            "start": start,
            "end": last if last and last >= start else None,
            "totals": s["totals"],
            "previous": s["previous"],
            "queries": s["queries"][:8],
            "not_comparable": why,
        }

    stores = await sales.stores(session, workspace_id)
    if stores and out["ga"]:
        why = out["ga"]["not_comparable"]
        if len(stores) > 1 or out["properties"] > 1:
            why = (
                "this workspace has more than one store or Analytics property, so visits "
                "can't be matched to one store's orders"
            )
        elif not stores[0]["history_done"]:
            why = "the store's order history is still importing"
        elif not why:
            shares = [
                x
                for x in (
                    await _online_share(session, workspace_id, start, end),
                    await _online_share(session, workspace_id, prev_start, prev_end),
                )
                if x is not None
            ]
            if shares and min(shares) < MIN_ONLINE_SHARE:
                why = (
                    f"only {min(shares) * 100:.0f}% of orders were placed in the online store, "
                    "and the others have no website visit"
                )
        out["not_explained"] = why
    return out


# --- why sales changed --------------------------------------------------------------


def _chg(now: float | None, before: float | None) -> float | None:
    if now is None or not before:
        return None
    return (now - before) / abs(before) * 100


def _moved(p: float | None) -> str:
    if p is None:
        return "have no earlier figure"
    if abs(p) < 1:
        return "held steady"
    return f"{'rose' if p > 0 else 'fell'} {abs(p):.0f}%"


def _rate(v: float) -> str:
    """Orders per 100 visits, with enough digits to see a change."""
    return f"{v:.2f}" if v < 10 else f"{v:.1f}"


def biggest_mover(ga: dict[str, Any], up: bool) -> dict[str, Any] | None:
    rows = [c for c in ga["channels"] if (c["sessions"] - c["previous_sessions"] > 0) == up]
    rows = [c for c in rows if c["sessions"] != c["previous_sessions"]]
    return max(rows, key=lambda c: abs(c["sessions"] - c["previous_sessions"]), default=None)


def diagnose(inp: dict[str, Any]) -> dict[str, Any] | None:
    """Which part of net sales = visits x orders per visit x net sales per order moved.

    None without a store and Google Analytics; {"status": "unknown", "reason"} when the
    two can't be compared; otherwise {"status": "ok", "main", "parts", ...}."""
    site, store = inp.get("website") or {}, inp.get("store")
    ga = site.get("ga")
    if not ga or not store:
        return None
    if site.get("not_explained"):
        return {"status": "unknown", "reason": site["not_explained"]}
    t, p = store["period"]["totals"], store["period"]["previous"]
    now = (ga["totals"]["sessions"], t.get("orders") or 0, float(t.get("net_sales") or 0))
    before = (ga["previous"]["sessions"], p.get("orders") or 0, float(p.get("net_sales") or 0))
    if min(*now, *before) <= 0 or max(now[1], before[1]) < MIN_ORDERS:
        return {"status": "unknown", "reason": "there are too few orders to compare"}
    parts = {
        "visits": (float(now[0]), float(before[0])),
        "rate": (now[1] / now[0] * 100, before[1] / before[0] * 100),
        "order_value": (now[2] / now[1], before[2] / before[1]),
    }
    change = now[2] - before[2]
    pct = _chg(now[2], before[2]) or 0.0
    log_total = math.log(now[2] / before[2])
    effects = {
        # As the ratio nears 1, change / log_total nears net sales itself.
        k: math.log(a / b) * (change / log_total if abs(log_total) > 1e-9 else now[2])
        for k, (a, b) in parts.items()
    }
    out = {
        "status": "ok",
        "change": change,
        "change_pct": pct,
        "parts": {
            k: {"now": a, "before": b, "change_pct": _chg(a, b), "effect": effects[k]}
            for k, (a, b) in parts.items()
        },
        "main": None,
        "mostly": False,
        "chance": False,
    }
    if abs(pct) < MIN_CHANGE_PCT:
        return out
    same = {k: v for k, v in effects.items() if v * change > 0}
    main = max(same, key=lambda k: abs(same[k]))
    out["main"] = main
    out["mostly"] = abs(same[main]) >= MAIN_SHARE * sum(abs(v) for v in same.values())
    # Order counts vary by chance (about the square root of the count): a change in
    # orders per visit within two standard errors is not firm evidence.
    noise = 2 * math.sqrt(1 / now[1] + 1 / before[1])
    out["chance"] = main == "rate" and abs(math.log(parts["rate"][0] / parts["rate"][1])) < noise
    return out


def _parts_text(d: dict[str, Any], f) -> dict[str, str]:
    pt = d["parts"]
    v, r, o = pt["visits"], pt["rate"], pt["order_value"]
    return {
        "visits": f"website visits {_moved(v['change_pct'])} ({f.num(v['before'])} to "
        f"{f.num(v['now'])})",
        "rate": f"orders per 100 visits {_moved(r['change_pct'])} ({_rate(r['before'])} to "
        f"{_rate(r['now'])})",
        "order_value": f"net sales per order {_moved(o['change_pct'])} "
        f"({f.money(o['before'])} to {f.money(o['now'])})",
    }


_CAUSE = {  # (sales fell, sales rose)
    "visits": ("fewer visitors", "more visitors"),
    "rate": ("fewer visitors buying", "more visitors buying"),
    "order_value": ("smaller orders", "bigger orders"),
}


def _lead(d: dict[str, Any]) -> str:
    up = d["change"] > 0
    cause = _CAUSE[d["main"]][up]
    rise = "rise" if up else "drop"
    how = f"Most of the {rise} comes from" if d["mostly"] else f"The biggest part of the {rise} is"
    return f"{how} {cause}"


def reason_sentence(inp: dict[str, Any], f) -> str:
    """One sentence for a summary, or "" when there is nothing firm to say."""
    d = diagnose(inp)
    if not d or d["status"] != "ok" or not d["main"] or d["chance"]:
        return ""
    texts = _parts_text(d, f)
    # Name the main part and, for visits and orders per visit, what the other did.
    other = {"visits": "rate", "rate": "visits"}.get(d["main"])
    tail = f", while {texts[other]}" if other else ""
    return f"{_lead(d)}: {texts[d['main']]}{tail}."


def _search_line(gsc: dict[str, Any] | None, up: bool, f) -> str:
    """What Search Console adds when organic visits moved the same way."""
    if not gsc or gsc["not_comparable"]:
        return ""
    c = _chg(gsc["totals"]["clicks"], gsc["previous"]["clicks"])
    i = _chg(gsc["totals"]["impressions"], gsc["previous"]["impressions"])
    if c is None or i is None or abs(c) < 10 or (c > 0) != up:
        return ""
    shown = "your pages also appeared in results less" if i <= -10 else None
    if i >= 10:
        shown = "your pages also appeared in results more"
    if abs(i) < 10:
        shown = "your pages appeared in results about as often"
    if (i > 0) != up and abs(i) >= 10:
        shown = f"although your pages appeared in results {'more' if i > 0 else 'less'}"
    return f" Google Search clicks {_moved(c)}; {shown} (Search Console)."


def why_sales_changed(inp: dict[str, Any], f) -> dict[str, Any]:
    """The full answer to "why did my sales change?"."""
    d = diagnose(inp)
    empty = {"answer": "", "details": [], "priority": "info"}
    if d is None:
        return empty
    t, p = inp["store"]["period"]["totals"], inp["store"]["period"]["previous"]
    net = f"{f.money(t['net_sales'])} against {f.money(p['net_sales'])} in the period before"
    if d["status"] != "ok":
        reason = d["reason"][:1].upper() + d["reason"][1:]
        return {
            **empty,
            "answer": f"Net sales were {net}. getmatics can't tell yet whether visits or buying "
            f"changed. {reason}.",
        }
    texts = _parts_text(d, f)
    details = [
        {
            "label": label,
            "value": f"{'+' if d['parts'][k]['effect'] >= 0 else ''}"
            f"{f.money(d['parts'][k]['effect'])}",
            "sub": texts[k][:1].upper() + texts[k][1:],
        }
        for k, label in (
            ("visits", "From website visits"),
            ("rate", "From orders per visit"),
            ("order_value", "From order size"),
        )
    ]
    if not d["main"]:
        return {
            "answer": f"Net sales are about the same: {net} ({d['change_pct']:+.0f}%). "
            f"{texts['visits'][:1].upper() + texts['visits'][1:]}, {texts['rate']} and "
            f"{texts['order_value']}.",
            "details": details,
            "priority": "info",
        }
    up = d["change"] > 0
    rest = [texts[k] for k in ("visits", "rate", "order_value") if k != d["main"]]
    ans = (
        f"{_lead(d)}. Net sales {_moved(d['change_pct'])}, {net}: {texts[d['main']]}, while "
        f"{rest[0]} and {rest[1]}."
    )
    ga = inp["website"]["ga"]
    if d["main"] == "visits":
        c = biggest_mover(ga, up)
        if c:
            ans += (
                f" {c['name']} {'gained' if up else 'lost'} the most visits "
                f"({f.num(c['previous_sessions'])} to {f.num(c['sessions'])})."
            )
            if c["name"] == "Organic Search":
                ans += _search_line(inp["website"].get("gsc"), up, f)
    elif d["main"] == "rate" and not up:
        c = biggest_mover(ga, True)
        if (d["parts"]["visits"]["change_pct"] or 0) >= 5 and c:
            ans += f" The extra visits came mostly from {c['name']}."
        ans += " Worth checking: stock, prices, shipping costs and the checkout."
    if d["chance"]:
        ans += (
            f" With {f.num(t['orders'])} orders, a change this size in orders per visit can "
            "also be chance."
        )
    return {"answer": ans, "details": details, "priority": "good" if up else "warning"}


# --- website questions -----------------------------------------------------------------

ANSWERED = {
    "sales_change_reason",
    "website_traffic",
    "traffic_sources",
    "landing_pages",
    "organic_revenue",
    "organic_traffic",
    "organic_keywords",
    "organic_trend",
}


def _ga_change(ga: dict[str, Any], key: str) -> float | None:
    return None if ga["not_comparable"] else _chg(ga["totals"][key], ga["previous"][key])


def _gsc_change(gsc: dict[str, Any], key: str) -> float | None:
    return None if gsc["not_comparable"] else _chg(gsc["totals"][key], gsc["previous"][key])


def _vs(p: float | None) -> str:
    if p is None:
        return ""
    if abs(p) < 1:
        return ", flat on the period before"
    return f", {'up' if p > 0 else 'down'} {abs(p):.0f}% on the period before"


def _which(n: int, name: str, what: str) -> str:
    return f" This is {name}, the busiest of {n} {what}." if n > 1 else ""


def answer(qid: str, inp: dict[str, Any], f, ga_f) -> dict[str, Any]:
    """``f`` formats the store's currency, ``ga_f`` the GA4 property's."""
    site = inp.get("website") or {}
    ga, gsc = site.get("ga"), site.get("gsc")
    ans, details, prio = "", [], "info"
    if qid == "sales_change_reason":
        return why_sales_changed(inp, f)
    if ga and qid in ("website_traffic", "traffic_sources", "landing_pages", "organic_revenue"):
        t = ga["totals"]
        n = t["sessions"]
        note = _which(site["properties"], ga["name"], "Analytics properties")
        if ga["not_comparable"] and n:
            note += f" No comparison: {ga['not_comparable']}."
        if not n:
            ans, note = "Google Analytics recorded no visits in this period.", ""
        elif qid == "website_traffic":
            ch = _ga_change(ga, "sessions")
            ans = (
                f"{f.num(n)} website visits{_vs(ch)}, with {f.num(t['new_users'])} new visitors. "
                f"{(t['engagement_rate'] or 0) * 100:.0f}% were engaged (10 seconds or "
                "more, a key event or 2+ pages)."
            )
            details = [
                {"label": "Visits", "value": f.num(n), "change": ch},
                {
                    "label": "New visitors",
                    "value": f.num(t["new_users"]),
                    "change": _ga_change(ga, "new_users"),
                },
                {
                    "label": "Key events",
                    "value": f.num(t["key_events"]),
                    "change": _ga_change(ga, "key_events"),
                },
            ]
            prio = "warning" if (ch or 0) <= -20 else "good" if (ch or 0) >= 0 else "info"
        elif qid == "traffic_sources":
            top = [c for c in ga["channels"] if c["sessions"]][:6]
            if top:
                ans = (
                    f"{top[0]['name']} brought the most visits: {f.num(top[0]['sessions'])} "
                    f"({top[0]['sessions'] / n * 100:.0f}% of all)."
                )
            details = [
                {
                    "label": c["name"],
                    "value": f.num(c["sessions"]),
                    "sub": f"{c['sessions'] / n * 100:.0f}% of visits",
                    "change": None
                    if ga["not_comparable"]
                    else _chg(c["sessions"], c["previous_sessions"]),
                }
                for c in top
            ]
        elif qid == "landing_pages":
            pages = ga["landing_pages"]
            if pages:
                ans = (
                    f"{pages[0]['name']} brings the most visits: {f.num(pages[0]['sessions'])} "
                    f"start there ({f.num(pages[0]['key_events'])} key events)."
                )
                good = [x for x in pages if x["key_events_per_session"]]
                best = max(good, key=lambda x: x["key_events_per_session"], default=None)
                if best and best is not pages[0]:
                    ans += (
                        f" Of the busiest pages, {best['name']} gets the most key events per "
                        f"visit ({best['key_events_per_session'] * 100:.1f} per 100)."
                    )
            details = [
                {
                    "label": x["name"],
                    "value": f"{f.num(x['sessions'])} visits",
                    "sub": f"{f.num(x['key_events'])} key events",
                }
                for x in pages
            ]
        else:  # organic_revenue
            org = next((c for c in ga["channels"] if c["name"] == "Organic Search"), None)
            if not t["revenue"]:
                ans = (
                    "Google Analytics records no purchase revenue for this site, so revenue "
                    "can't be split by where visitors came from."
                )
            else:
                rev = org["revenue"] if org else 0.0
                ans = (
                    f"{ga_f.money(rev)} from {f.num(org['transactions'] if org else 0)} purchases "
                    f"after an organic search visit, {rev / t['revenue'] * 100:.0f}% of the "
                    "revenue Google Analytics recorded. This is what the site's tag records, "
                    "not verified sales."
                )
                details = [
                    {"label": c["name"], "value": ga_f.money(c["revenue"])}
                    for c in sorted(ga["channels"], key=lambda c: -c["revenue"])[:5]
                    if c["revenue"]
                ]
        ans = (ans + note) if ans else ""
    elif gsc and qid in ("organic_traffic", "organic_keywords", "organic_trend"):
        t, p = gsc["totals"], gsc["previous"]
        note = _which(site["sites"], gsc["name"], "Search Console sites")
        if gsc["end"] and str(gsc["end"]) < str(inp["period"]["end"]):
            note += f" Search Console has data up to {gsc['end']} so far."
        if not t["impressions"]:
            ans = "Search Console recorded no Google Search impressions in this period."
        elif qid == "organic_keywords":
            top = gsc["queries"]
            if top:
                ans = (
                    f"“{top[0]['name']}” brings the most clicks from Google Search: "
                    f"{f.num(top[0]['clicks'])} at average position {top[0]['position']:.1f}."
                )
            else:
                ans = "Search Console shares no search queries for this period."
            details = [
                {
                    "label": q["name"],
                    "value": f"{f.num(q['clicks'])} clicks",
                    "sub": f"position {q['position']:.1f} · {f.num(q['impressions'])} impressions",
                }
                for q in top
            ]
            ans += note
        else:
            ch, ich = _gsc_change(gsc, "clicks"), _gsc_change(gsc, "impressions")
            details = [
                {"label": "Clicks", "value": f.num(t["clicks"]), "change": ch},
                {"label": "Impressions", "value": f.num(t["impressions"]), "change": ich},
                {"label": "Average position", "value": f"{t['position']:.1f}"},
            ]
            prio = "warning" if (ch or 0) <= -20 else "good" if (ch or 0) >= 0 else "info"
            if qid == "organic_traffic":
                ans = (
                    f"{f.num(t['clicks'])} clicks from Google Search{_vs(ch)}, from "
                    f"{f.num(t['impressions'])} impressions at average position "
                    f"{t['position']:.1f}."
                )
            elif ch is None:
                ans = f"Not enough to compare yet: {gsc['not_comparable'] or 'no earlier clicks'}."
                prio = "info"
            else:
                word = "Yes" if ch >= 1 else "No" if ch <= -1 else "It is flat"
                ans = (
                    f"{word}: clicks from Google Search {_moved(ch)} ({f.num(p['clicks'])} to "
                    f"{f.num(t['clicks'])}) and impressions {_moved(ich)}. Average position went "
                    f"from {p['position']:.1f} to {t['position']:.1f} (lower is better)."
                )
            ans += note
    return {"answer": ans, "details": details, "priority": prio}


# --- which question is meant --------------------------------------------------------------

_SITE = r"website|web ?site|google analytics|ga4|landing pages?|search console|organic|seo"
_VISITS = r"traffic|visitors?|visits?|sessions?|bounce|engagement"
_ADS = r"campaigns?|ads?|ad ?groups?|keywords?|search terms?|cpc|ctr|roas"
_MONEY = r"sales|revenue|orders?|income|turnover|selling|sell(?:s|ing)?|sold"
_MOVE = (
    r"why|drop(?:s|ped|ping)?|f[ae]ll(?:s|en|ing)?|down|decreas\w*|declin\w*|lower|less|fewer|"
    r"slow\w*|chang\w*|ris(?:e|ing)|rose|up|increas\w*|grew|grow\w*|higher"
)


def _has(words: str, q: str) -> bool:
    return re.search(rf"\b(?:{words})\b", q, re.I) is not None


def about_website(question: str) -> bool:
    """Is the question about website visits or organic search (not ads or sales)?"""
    return _has(_SITE, question) or (_has(_VISITS, question) and not _has(_ADS, question))


def about_sales_change(question: str) -> bool:
    """ "Why did sales drop?", "are fewer visitors buying?" (not a question on ads)."""
    q = question
    if _has(_ADS, q) or _has("organic|seo|products?|profit", q):
        return False
    if _has(r"why|reasons?|cause[sd]?|because|explain", q) and _has(_MONEY, q) and _has(_MOVE, q):
        return True
    return _has(_VISITS + "|people", q) and _has(r"buy(?:ing)?|bought|purchas\w*", q)


def intent(question: str) -> str | None:
    """The built-in website question that is meant (see insights.QUESTIONS)."""
    q = question
    if about_sales_change(q):
        return "sales_change_reason"
    if not about_website(q):
        return None
    if _has("landing pages?", q) or (_has("pages?", q) and _has("best|top|most|which", q)):
        return "landing_pages"
    if _has("organic|seo|search console|google search", q):
        if _has("revenue|sales|money|earn", q):
            return "organic_revenue"
        if _has(r"keywords?|quer(?:y|ies)|search(?:es)? terms?|words?", q):
            return "organic_keywords"
        if _has(_MOVE + "|trend|better|worse", q):
            return "organic_trend"
        return "organic_traffic"
    if _has(r"where|sources?|channels?|come from|came from|coming from", q):
        return "traffic_sources"
    return "website_traffic"
