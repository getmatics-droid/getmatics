"""Branded monthly client report: one calendar month of a workspace, for an agency to
save as PDF and send to its client.

  GET /api/workspaces/{id}/client-report?month=2026-11   figures, summary, branding
  PUT /api/workspaces/{id}/client-report/notes           summary and next steps
  GET /api/organizations/{id}/report-branding
  PUT /api/organizations/{id}/report-branding            (owners and admins)

The report compares the month with the calendar month before it (or, while the month is
running, with the same days of that month). A change is only given when the earlier month
is fully imported; otherwise a half-imported month would look like growth.

``checks`` are for the person preparing the report (importing, late conversions, ...).
They are shown on screen only and never printed. ``highlights`` is the automatic
summary, used until somebody writes their own.

Terms follow the rest of the app: conversions are what an ad platform reports and are
never called sales; platforms' conversions are never added together; money in different
currencies is never added together; missing figures are left out, never shown as zero.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
import sys
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics import audit
from getmatics.auth.routes import current_user_id
from getmatics.billing import plans
from getmatics.db import tenant_session
from getmatics.metrics import quality, sales, service, web
from getmatics.metrics.insights import _Fmt
from getmatics.tenancy import permissions
from getmatics.tenancy.models import Organization, OrganizationMember, OrgRole, Workspace

router = APIRouter(prefix="/api", tags=["client reports"])
ReportsPlan = Depends(plans.require_pro("The client report"))
UserId = Annotated[uuid.UUID, Depends(current_user_id)]

MAX_MONTHS_BACK = 36
MAX_LOGO_BYTES = 300_000
TOP_CAMPAIGNS = 5
TOP_PRODUCTS = 5
PLATFORM_NAMES = {"google_ads": "Google Ads", "meta_ads": "Meta Ads"}
# Too few conversions to call one campaign the best at anything.
MIN_CONVERSIONS = 5


def _today() -> date:
    return datetime.now(UTC).date()


# --- periods -------------------------------------------------------------------------


def month_start(value: str) -> date:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", value):
        raise service.BadRequest("month must look like 2026-11")
    return date(int(value[:4]), int(value[5:]), 1)


def _next_month(d: date) -> date:
    return (d.replace(day=1) + timedelta(days=32)).replace(day=1)


def periods(month: date, today: date) -> dict[str, Any]:
    """The month (up to yesterday while it runs) and what it is compared with."""
    yesterday = today - timedelta(days=1)
    if month > yesterday:
        raise service.BadRequest("This month has no complete day to report on yet")
    if (today.year - month.year) * 12 + today.month - month.month > MAX_MONTHS_BACK:
        raise service.BadRequest(f"Reports go back {MAX_MONTHS_BACK} months")
    last = _next_month(month) - timedelta(days=1)
    complete = last <= yesterday
    end = last if complete else yesterday
    prev_last = month - timedelta(days=1)
    prev_start = prev_last.replace(day=1)
    prev_end = prev_last if complete else min(prev_last, prev_start + (end - month))
    return {
        "start": month,
        "end": end,
        "previous_start": prev_start,
        "previous_end": prev_end,
        "complete": complete,
    }


def _f(v: Any) -> float | None:
    return None if v is None else float(v)


def _pct(now: Any, before: Any) -> float | None:
    now, before = _f(now), _f(before)
    if now is None or not before:
        return None
    return round((now - before) / abs(before) * 100, 1)


def figure(now: Any, before: Any = None) -> dict[str, float | None]:
    return {"value": _f(now), "previous": _f(before), "change_pct": _pct(now, before)}


def _figures(now: dict, before: dict | None, keys: tuple[str, ...]) -> dict[str, Any]:
    return {k: figure(now.get(k), (before or {}).get(k)) for k in keys}


# --- sections ------------------------------------------------------------------------

AD_KEYS = (
    "cost",
    "impressions",
    "clicks",
    "ctr",
    "avg_cpc",
    "conversions",
    "conversion_rate",
    "cost_per_conversion",
    "conversions_value",
    "roas",
)


async def _ads(
    s: AsyncSession, scope: service.Scope, p: dict[str, Any], checks: list[str]
) -> dict[str, Any] | None:
    if not scope.accounts:
        return None
    q = await quality.assess(s, scope.accounts, "campaign_daily", p["start"], p["end"])
    checks += q.warnings
    before = await quality.assess(
        s, scope.accounts, "campaign_daily", p["previous_start"], p["previous_end"]
    )
    comparable = all(c["from"] and c["from"] <= p["previous_start"] for c in before.coverage)
    if not comparable:
        checks.append("The month before is not fully imported for ads, so changes are left out.")

    async def total(accounts: list) -> tuple[dict | None, dict | None]:
        def at(start: date, end: date) -> service.Scope:
            return service.Scope(scope.workspace_id, scope.workspace_name, accounts, start, end)

        now = await service.account_summary(s, at(p["start"], p["end"]))
        prev = await service.account_summary(s, at(p["previous_start"], p["previous_end"]))
        return now["totals"], prev["totals"] if comparable else None

    # One row per platform and currency: conversions of two platforms are never added up.
    groups: dict[tuple[str, str | None], list] = {}
    for a in scope.accounts:
        groups.setdefault((a.platform, a.currency), []).append(a)
    currencies = {a.currency for a in scope.accounts}
    rows = []
    for (platform, currency), accounts in groups.items():
        now, prev = await total(accounts)
        if now is None:  # nothing ran on this platform in the month
            continue
        name = PLATFORM_NAMES.get(platform, platform)
        rows.append(
            {
                "platform": platform,
                "name": name if len(currencies) == 1 else f"{name} ({currency})",
                "currency": currency,
                "figures": _figures(now, prev, AD_KEYS),
            }
        )
    if not rows:
        checks.append("No ads ran in this month, so the report has no advertising section.")
        return None
    rows.sort(key=lambda r: -(r["figures"]["cost"]["value"] or 0))
    single = len(rows) == 1
    totals = None
    if len(currencies) == 1:
        now, prev = await total(scope.accounts)
        # Across platforms only what truly adds up.
        keys = AD_KEYS if single else ("cost", "impressions", "clicks", "ctr", "avg_cpc")
        totals = _figures(now or {}, prev, keys)
    else:
        checks.append(
            "The ad accounts use different currencies, so the report has no total ad spend."
        )
    daily = None
    if totals:
        by_day: dict[date, dict[str, float]] = {}
        for r in (await service.trend(s, scope))["results"]:
            d = by_day.setdefault(r["period"], {"cost": 0.0, "clicks": 0.0, "conversions": 0.0})
            for k in d:
                d[k] += _f(r.get(k)) or 0.0
        daily = [
            {"date": d, **v} if single else {"date": d, "cost": v["cost"], "clicks": v["clicks"]}
            for d, v in sorted(by_day.items())
        ]
    ranked = await service.ranked(s, scope, "campaign", limit=TOP_CAMPAIGNS)
    campaigns = [
        {
            "name": r["campaign"],
            "platform": PLATFORM_NAMES.get(r.get("platform") or "google_ads"),
            "currency": r["currency"],
            **{
                k: _f(r.get(k))
                for k in ("cost", "conversions", "cost_per_conversion", "conversions_value", "roas")
            },
        }
        for r in ranked["results"]
        if r.get("cost")
    ]
    return {
        "currency": currencies.pop() if len(currencies) == 1 else None,
        "totals": totals,
        "platforms": rows,
        "daily": daily,
        "campaigns": campaigns,
        "campaign_count": ranked["total_rows"],
    }


SALES_KEYS = (
    "net_sales",
    "orders",
    "average_order_value",
    "new_customers",
    "returning_customers",
    "refunds",
)
BLENDED_KEYS = ("ad_spend", "total_roas", "cost_per_new_customer")


async def _sales(
    s: AsyncSession, ws: uuid.UUID, p: dict[str, Any], checks: list[str]
) -> list[dict[str, Any]]:
    stores = await sales.stores(s, ws)
    if not stores:
        return []
    now = await sales.summary(s, ws, p["start"], p["end"], products_limit=TOP_PRODUCTS)
    checks += now["warnings"]
    prev = await sales.summary(
        s, ws, p["previous_start"], p["previous_end"], include_daily=False, products_limit=1
    )
    # History that starts after the earlier month began would look like growth.
    starts = (
        await s.execute(
            text("SELECT history_done, history_from FROM shopify_stores WHERE workspace_id = :ws"),
            {"ws": ws},
        )
    ).all()
    comparable = all(
        r.history_done and (r.history_from is None or r.history_from <= p["previous_start"])
        for r in starts
    )
    if not comparable:
        checks.append(
            "The month before is not fully imported for the store, so changes are left out."
        )
    before = {c["currency"]: c for c in prev["currencies"]} if comparable else {}
    out = []
    for c in now["currencies"]:
        if not c["totals"]["orders"] and not c["totals"]["net_sales"]:
            checks.append("The store has no orders in this month.")
            continue
        b = before.get(c["currency"], {})
        out.append(
            {
                "currency": c["currency"],
                "figures": _figures(c["totals"], b.get("totals"), SALES_KEYS)
                | _figures(c["blended"], b.get("blended"), BLENDED_KEYS),
                "daily": [
                    {"date": d["date"], "net_sales": _f(d["net_sales"]), "orders": d["orders"]}
                    for d in c["daily"]
                ],
                "products": [
                    {
                        "name": r["product"],
                        "units": r["units"],
                        "orders": r["orders"],
                        "net_sales": _f(r["net_sales"]),
                    }
                    for r in c["top_products"]
                ],
            }
        )
    return out


async def _website(
    s: AsyncSession, ws: uuid.UUID, p: dict[str, Any], checks: list[str]
) -> dict[str, Any] | None:
    sources = await web.sources(s, ws)
    if not sources:
        return None
    now = await web.summary(s, ws, p["start"], p["end"], include_daily=False, limit=5)
    prev = await web.summary(
        s, ws, p["previous_start"], p["previous_end"], include_daily=False, limit=1
    )

    def before(rows: list[dict], key: str, item: dict) -> dict | None:
        start = item["imported_from"]
        if not item["history_complete"] or (start and start > p["previous_start"]):
            return None
        return next((r["totals"] for r in rows if r[key] == item[key]), None)

    sites, searches = [], []
    for g in now["analytics"]["properties"]:
        if not g["totals"]["sessions"]:
            checks.append(f"{g['name']}: Google Analytics has no visits in this month.")
            continue
        old = before(prev["analytics"]["properties"], "property_id", g)
        sites.append(
            {
                "name": g["name"],
                "figures": _figures(
                    g["totals"], old, ("sessions", "new_users", "engagement_rate", "key_events")
                ),
                "channels": [
                    {"name": c["name"], "sessions": c["sessions"]} for c in g["channels"][:5]
                ],
            }
        )
    for g in now["search"]["sites"]:
        if not g["totals"]["impressions"]:
            checks.append(f"{g['name']}: Search Console has no data in this month.")
            continue
        old = before(prev["search"]["sites"], "site_url", g)
        searches.append(
            {
                "name": g["name"],
                "figures": _figures(g["totals"], old, ("clicks", "impressions", "ctr", "position")),
                "queries": [
                    {"name": r["name"], "clicks": r["clicks"], "position": r["position"]}
                    for r in g["queries"]
                    if r["clicks"]
                ],
            }
        )
    # The anonymised-queries remark is a definition, not something to act on.
    checks += [w for w in now["warnings"] if "anonymised" not in w]
    return {"analytics": sites, "search": searches} if sites or searches else None


# --- automatic summary ---------------------------------------------------------------


def _round(v: float, places: int = 0) -> float:
    """Half up, like the figures in the browser: 2.5 is 3 in the text and in the table."""
    return float(Decimal(str(v)).quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP))


def _num(v: float | None) -> str:
    """Conversions can be fractions: one decimal while small, none from 100."""
    v = v or 0
    return f"{_round(v, 0 if abs(v) >= 100 else 1):,.1f}".removesuffix(".0")


def highlights(r: dict[str, Any], against: str) -> list[str]:
    """Three to six plain sentences for the client. ``against``: e.g. "October"."""

    def moved(f: dict[str, Any], prefix: str = ", ") -> str:
        p = f.get("change_pct")
        if p is None:
            return ""
        if abs(p) < 0.5:
            return f"{prefix}about the same as {against}"
        return f"{prefix}{'up' if p > 0 else 'down'} {_round(abs(p)):,.0f}% on {against}"

    def plural(n: float, word: str) -> str:
        return f"{_num(n)} {word}{'' if n == 1 else 's'}"

    def money(v: float | None, currency: str | None) -> str:
        return _Fmt(currency).money(_round(v or 0, 0 if abs(v or 0) >= 1000 else 2))

    out: list[str] = []
    for c in r["sales"]:
        f, cur = c["figures"], c["currency"]
        orders = f["orders"]["value"] or 0
        out.append(
            f"Net sales were {money(f['net_sales']['value'], cur)} from "
            f"{plural(orders, 'order')}{moved(f['net_sales'])}."
        )
        if c["products"] and (c["products"][0]["net_sales"] or 0) > 0:
            top = c["products"][0]
            out.append(
                f"{top['name']} was the best seller, with {money(top['net_sales'], cur)} in sales."
            )
    ads = r["ads"]
    if ads and ads["totals"]:
        t = ads["totals"]
        line = f"Ad spend was {money(t['cost']['value'], ads['currency'])}{moved(t['cost'])}"
        blended = r["sales"][0]["figures"] if len(r["sales"]) == 1 else {}
        roas = (blended.get("total_roas") or {}).get("value")
        if roas:
            line += f". Net sales were {roas:.1f} times ad spend"
        out.append(line + ".")
    for row in (ads or {}).get("platforms", []):
        f = row["figures"]
        conv = f["conversions"]["value"] or 0
        if conv:
            out.append(
                f"{row['name']} reported {plural(conv, 'conversion')} at "
                f"{money(f['cost_per_conversion']['value'], row['currency'])} each"
                f"{moved(f['conversions'], '; conversions were ')}."
            )
    best = max(
        (c for c in (ads or {}).get("campaigns", []) if (c["conversions"] or 0) >= MIN_CONVERSIONS),
        key=lambda c: c["conversions"],
        default=None,
    )
    # "Most conversions" only within one platform: each platform counts its own way.
    if best and len(ads["platforms"]) == 1 and len(ads["campaigns"]) > 1:
        out.append(
            f"Among the biggest campaigns, {best['name']} brought the most conversions "
            f"({_num(best['conversions'])})."
        )
    analytics = (r["website"] or {}).get("analytics", [])
    for g in analytics:
        f = g["figures"]
        # A property's name is internal ("Shop - GA4"); it only helps to tell two apart.
        site = "The website" if len(analytics) == 1 else g["name"]
        line = f"{site} had {plural(f['sessions']['value'], 'visit')}{moved(f['sessions'])}"
        if g["channels"]:
            line += f". The largest source was {g['channels'][0]['name']}"
        out.append(line + ".")
    for g in (r["website"] or {}).get("search", []):
        f = g["figures"]
        out.append(
            f"Unpaid Google Search brought {plural(f['clicks']['value'], 'click')}"
            f"{moved(f['clicks'])}."
        )
    return out


# --- branding and notes --------------------------------------------------------------


async def branding(s: AsyncSession, organization_id: uuid.UUID) -> dict[str, Any]:
    org = await s.get(Organization, organization_id)
    row = (
        await s.execute(
            text(
                "SELECT name, logo, color, contact FROM report_branding WHERE organization_id = :o"
            ),
            {"o": organization_id},
        )
    ).first()
    return {
        "name": row.name if row else None,
        "default_name": org.name if org else None,
        "logo": row.logo if row else None,
        "color": row.color if row else None,
        "contact": row.contact if row else None,
        "is_set": row is not None,
    }


async def _notes(s: AsyncSession, ws: uuid.UUID, month: date) -> dict[str, Any]:
    row = (
        await s.execute(
            text(
                "SELECT summary, next_steps, updated_at FROM report_notes "
                "WHERE workspace_id = :ws AND month = :m"
            ),
            {"ws": ws, "m": month},
        )
    ).first()
    return {
        "summary": row.summary if row else None,
        "next_steps": row.next_steps if row else None,
        "updated_at": row.updated_at if row else None,
    }


async def report(
    s: AsyncSession, workspace_id: uuid.UUID, month: date, today: date | None = None
) -> dict[str, Any]:
    p = periods(month, today or _today())
    scope = await service.resolve(s, workspace_id, p["start"], p["end"])
    ws = await s.get(Workspace, workspace_id)
    role = await permissions.workspace_role(s, workspace_id)
    checks: list[str] = []
    if not p["complete"]:
        checks.append("This month is still running. The report covers it up to yesterday.")
    out: dict[str, Any] = {
        "workspace": {"id": ws.id, "name": ws.name, "organization_id": ws.organization_id},
        "month": month.strftime("%Y-%m"),
        "period": {"start": p["start"], "end": p["end"]},
        "previous_period": {"start": p["previous_start"], "end": p["previous_end"]},
        "complete": p["complete"],
        "branding": await branding(s, ws.organization_id),
        "notes": await _notes(s, workspace_id, month),
        "can_edit": permissions.can(role, "manage"),
        "can_brand": role in ("owner", "admin"),
        "sales": await _sales(s, workspace_id, p, checks),
        "ads": await _ads(s, scope, p, checks),
        "website": await _website(s, workspace_id, p, checks),
    }
    against = p["previous_start"].strftime("%B")
    out["highlights"] = highlights(out, against if p["complete"] else f"the same days of {against}")
    out["checks"] = list(dict.fromkeys(checks))
    return out


# --- routes --------------------------------------------------------------------------


async def _require(s: AsyncSession, workspace_id: uuid.UUID, capability: str, message: str) -> None:
    role = await permissions.workspace_role(s, workspace_id)
    if role is None:
        raise HTTPException(404, "Workspace not found")
    if not permissions.can(role, capability):
        raise HTTPException(403, message)


@router.get("/workspaces/{workspace_id}/client-report", dependencies=[ReportsPlan])
async def get_report(workspace_id: uuid.UUID, month: str, user_id: UserId) -> dict[str, Any]:
    async with tenant_session(user_id) as s:
        await _require(s, workspace_id, "export", "Your role cannot create client reports")
        try:
            return await report(s, workspace_id, month_start(month))
        except service.NotFound as exc:
            raise HTTPException(404, "Workspace not found") from exc
        except service.BadRequest as exc:
            raise HTTPException(422, str(exc)) from exc


def _blank(value: str | None) -> str | None:
    return (value or "").strip() or None


class NotesIn(BaseModel):
    month: str
    summary: str | None = Field(default=None, max_length=4000)
    next_steps: str | None = Field(default=None, max_length=4000)

    _strip = field_validator("summary", "next_steps")(_blank)


@router.put("/workspaces/{workspace_id}/client-report/notes", dependencies=[ReportsPlan])
async def put_notes(workspace_id: uuid.UUID, body: NotesIn, user_id: UserId) -> dict[str, Any]:
    """Empty text goes back to the automatic summary / no next steps."""
    async with tenant_session(user_id) as s:
        await _require(
            s, workspace_id, "manage", "Only owners, admins and managers can edit the report"
        )
        try:
            month = month_start(body.month)
            periods(month, _today())
        except service.BadRequest as exc:
            raise HTTPException(422, str(exc)) from exc
        await s.execute(
            text(
                """
                INSERT INTO report_notes (workspace_id, month, summary, next_steps, updated_by)
                VALUES (:ws, :m, :summary, :next_steps, :by)
                ON CONFLICT (workspace_id, month) DO UPDATE
                  SET summary = excluded.summary, next_steps = excluded.next_steps,
                      updated_by = excluded.updated_by, updated_at = now()
                """
            ),
            {
                "ws": workspace_id,
                "m": month,
                "summary": body.summary,
                "next_steps": body.next_steps,
                "by": user_id,
            },
        )
        await audit.record(
            s,
            "client_report.notes_updated",
            actor=user_id,
            workspace_id=workspace_id,
            target=body.month,
        )
        return await _notes(s, workspace_id, month)


class BrandingIn(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    logo: str | None = Field(default=None, max_length=MAX_LOGO_BYTES * 2)
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    contact: str | None = Field(default=None, max_length=200)

    _strip = field_validator("name", "contact")(_blank)

    @field_validator("color")
    @classmethod
    def _lower(cls, value: str | None) -> str | None:
        return value.lower() if value else None

    @field_validator("logo")
    @classmethod
    def _image(cls, value: str | None) -> str | None:
        """A PNG or JPEG data URL. The portal converts other pictures to PNG first."""
        if not value:
            return None
        kinds = {
            "data:image/png;base64,": b"\x89PNG\r\n\x1a\n",
            "data:image/jpeg;base64,": b"\xff\xd8\xff",
        }
        for prefix, magic in kinds.items():
            if value.startswith(prefix):
                try:
                    raw = base64.b64decode(value[len(prefix) :], validate=True)
                except (binascii.Error, ValueError) as exc:
                    raise ValueError("The logo file could not be read") from exc
                if not raw.startswith(magic):
                    raise ValueError("The logo file could not be read")
                if len(raw) > MAX_LOGO_BYTES:
                    raise ValueError("The logo file is too large")
                return value
        raise ValueError("The logo must be a PNG or JPEG image")


async def _org_role(s: AsyncSession, organization_id: uuid.UUID, user_id: uuid.UUID):
    member = await s.get(OrganizationMember, (organization_id, user_id))
    if member is None:
        raise HTTPException(404, "Organization not found")
    return member.role


@router.get("/organizations/{organization_id}/report-branding")
async def get_branding(organization_id: uuid.UUID, user_id: UserId) -> dict[str, Any]:
    async with tenant_session(user_id) as s:
        await _org_role(s, organization_id, user_id)
        return await branding(s, organization_id)


@router.put("/organizations/{organization_id}/report-branding")
async def put_branding(
    organization_id: uuid.UUID, body: BrandingIn, user_id: UserId
) -> dict[str, Any]:
    async with tenant_session(user_id) as s:
        if await _org_role(s, organization_id, user_id) not in (OrgRole.OWNER, OrgRole.ADMIN):
            raise HTTPException(403, "Only owners and admins can change report branding")
        await s.execute(
            text(
                """
                INSERT INTO report_branding
                  (organization_id, name, logo, color, contact, updated_by)
                VALUES (:o, :name, :logo, :color, :contact, :by)
                ON CONFLICT (organization_id) DO UPDATE
                  SET name = excluded.name, logo = excluded.logo, color = excluded.color,
                      contact = excluded.contact, updated_by = excluded.updated_by,
                      updated_at = now()
                """
            ),
            {"o": organization_id, "by": user_id, **body.model_dump()},
        )
        await audit.record(
            s,
            "report_branding.updated",
            actor=user_id,
            organization_id=organization_id,
            details={"logo": body.logo is not None, "color": body.color},
        )
        return await branding(s, organization_id)


if __name__ == "__main__":  # demo server: report figures on stdin -> automatic summary
    _in = json.load(sys.stdin)
    print(json.dumps(highlights(_in["report"], _in["against"])))
