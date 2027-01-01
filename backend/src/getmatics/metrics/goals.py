"""Business goals: what each conversion action means, and month-to-date progress
against the workspace's targets.

Conversion outcomes. Google Ads counts every conversion action in "Conversions".
The business decides which of them are purchases, leads, calls, forms or sign-ups;
cost per lead counts only actions mapped to lead outcomes. Until someone saves a
mapping, we suggest one from Google's category, and lead figures show as unavailable.

Progress. Each target becomes one line: the month-to-date figure, a projection to the
month's end where that makes sense, and a state (on track, at risk, off track). A
target that needs data we do not have (verified revenue before Shopify, leads before
the mapping) is "unavailable" with the reason, never zero.
"""

from __future__ import annotations

import calendar
import dataclasses
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    ForeignKey,
    String,
    Table,
    Uuid,
    func,
    select,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.metrics import sales, service, targets
from getmatics.sync import dates
from getmatics.sync import tables as t
from getmatics.tenancy.models import Base

Outcome = Literal["purchase", "lead", "call", "form", "signup", "other", "ignore"]
OUTCOMES: dict[str, str] = {
    "purchase": "Purchase",
    "lead": "Lead",
    "call": "Call",
    "form": "Form submission",
    "signup": "Sign-up",
    "other": "Other",
    "ignore": "Not a business result",
}
LEAD_OUTCOMES = frozenset({"lead", "call", "form"})

conversion_outcomes = Table(
    "conversion_outcomes",
    Base.metadata,
    Column("workspace_id", Uuid, ForeignKey("workspaces.id"), nullable=False),
    Column("ad_account_id", Uuid, ForeignKey("ad_accounts.id"), primary_key=True),
    Column("conversion_action_id", BigInteger, primary_key=True),
    Column("outcome", String(16), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_by", Uuid, ForeignKey("users.id")),
)

_CATEGORY = {
    "PURCHASE": "purchase",
    "STORE_SALE": "purchase",
    "SUBSCRIBE_PAID": "purchase",
    "SUBMIT_LEAD_FORM": "form",
    "REQUEST_QUOTE": "form",
    "BOOK_APPOINTMENT": "form",
    "CONTACT": "form",
    "PHONE_CALL_LEAD": "call",
    "LEAD": "lead",
    "IMPORTED_LEAD": "lead",
    "QUALIFIED_LEAD": "lead",
    "CONVERTED_LEAD": "lead",
    "SIGNUP": "signup",
}


def suggest(category: str | None, type_: str | None) -> str:
    """A starting point from Google's own category; people confirm it."""
    if type_ and "CALL" in type_.upper():
        return "call"
    return _CATEGORY.get((category or "").upper(), "other")


class InvalidMapping(ValueError):
    pass


# --- conversion actions and their outcomes ---------------------------------------


async def actions(session: AsyncSession, scope: service.Scope) -> dict[str, Any]:
    """The scope's conversion actions with their outcome (saved or suggested) and
    their conversions in the scope's period."""
    if not scope.accounts:
        return {"mapped": False, "actions": [], "outcomes": OUTCOMES}
    ca, cd, co = t.conversion_actions, t.conversion_action_daily, conversion_outcomes
    rows = (
        (await session.execute(select(ca).where(ca.c.ad_account_id.in_(scope.ids))))
        .mappings()
        .all()
    )
    saved = {
        (r.ad_account_id, r.conversion_action_id): r.outcome
        for r in (await session.execute(select(co).where(co.c.ad_account_id.in_(scope.ids)))).all()
    }
    sums = {
        (r.ad_account_id, r.conversion_action_id): (
            float(r.conv or 0),
            float(r.value or 0),
            float(r.all_conv or 0),
        )
        for r in (
            await session.execute(
                select(
                    cd.c.ad_account_id,
                    cd.c.conversion_action_id,
                    func.sum(cd.c.conversions).label("conv"),
                    func.sum(cd.c.conversions_value).label("value"),
                    func.sum(cd.c.all_conversions).label("all_conv"),
                )
                .where(
                    cd.c.ad_account_id.in_(scope.ids),
                    cd.c.date.between(scope.start, scope.end),
                )
                .group_by(cd.c.ad_account_id, cd.c.conversion_action_id)
            )
        ).all()
    }
    out = []
    for r in rows:
        key = (r["ad_account_id"], r["conversion_action_id"])
        acc = scope.by_id(r["ad_account_id"])
        conv, value, all_conv = sums.get(key, (0.0, 0.0, 0.0))
        if (
            r["type"] == "META_EVENT"
            and not all_conv
            and not r["include_in_conversions_metric"]
            and key not in saved
        ):
            continue  # a Meta event this account does not use: leave it out
        out.append(
            {
                "account": acc.customer_id,
                "account_name": acc.name,
                "platform": acc.platform,
                "conversion_action_id": str(r["conversion_action_id"]),
                "name": r["name"],
                "google_category": r["category"],
                "status": r["status"],
                "counted_in_conversions": r["include_in_conversions_metric"],
                "outcome": saved.get(key) or suggest(r["category"], r["type"]),
                "saved": key in saved,
                "conversions": conv,
                "conversions_value": value,
            }
        )
    out.sort(key=lambda a: (-a["conversions"], a["name"] or ""))
    return {"mapped": bool(saved), "actions": out, "outcomes": OUTCOMES}


async def save_mapping(
    session: AsyncSession,
    scope: service.Scope,
    actor: uuid.UUID,
    items: list[tuple[str, int, str]],
) -> None:
    """Save outcomes for (account customer id, conversion action id) pairs. Every
    account must be one of the workspace's selected accounts."""
    by_customer = {a.customer_id: a for a in scope.accounts}
    for account, action_id, outcome in items:
        acc = by_customer.get(account)
        if acc is None:
            raise InvalidMapping(f"Account {account} is not in this workspace")
        if outcome not in OUTCOMES:
            raise InvalidMapping(f"Unknown outcome {outcome}")
        stmt = insert(conversion_outcomes).values(
            workspace_id=scope.workspace_id,
            ad_account_id=acc.id,
            conversion_action_id=action_id,
            outcome=outcome,
            updated_by=actor,
        )
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[
                    conversion_outcomes.c.ad_account_id,
                    conversion_outcomes.c.conversion_action_id,
                ],
                set_={
                    "outcome": outcome,
                    "updated_by": actor,
                    "updated_at": func.now(),
                    "workspace_id": scope.workspace_id,
                },
            )
        )


async def outcome_totals(
    session: AsyncSession, scope: service.Scope
) -> dict[str, dict[str, float]] | None:
    """Conversions and value per saved outcome in the scope's period. None when no
    outcome has been saved for these accounts (lead figures are then unavailable)."""
    cd, co = t.conversion_action_daily, conversion_outcomes
    if not scope.accounts:
        return None
    has_mapping = await session.scalar(
        select(func.count()).select_from(co).where(co.c.ad_account_id.in_(scope.ids))
    )
    if not has_mapping:
        return None
    rows = (
        await session.execute(
            select(
                co.c.outcome,
                func.sum(cd.c.conversions).label("conv"),
                func.sum(cd.c.conversions_value).label("value"),
            )
            .select_from(
                cd.join(
                    co,
                    (co.c.ad_account_id == cd.c.ad_account_id)
                    & (co.c.conversion_action_id == cd.c.conversion_action_id),
                )
            )
            .where(cd.c.ad_account_id.in_(scope.ids), cd.c.date.between(scope.start, scope.end))
            .group_by(co.c.outcome)
        )
    ).all()
    out = {o: {"conversions": 0.0, "value": 0.0} for o in OUTCOMES}
    for r in rows:
        out[r.outcome] = {"conversions": float(r.conv or 0), "value": float(r.value or 0)}
    return out


# --- progress -----------------------------------------------------------------------

State = Literal["on_track", "at_risk", "off_track", "unavailable", "no_data"]


def _f(v: Any) -> float | None:
    return float(v) if isinstance(v, Decimal | int | float) else None


def _month_window(today: date) -> tuple[date, date, date, date, int, int]:
    start = today.replace(day=1)
    end = max(start, today - timedelta(days=1))  # completed days; the 1st shows itself
    days_in_month = calendar.monthrange(today.year, today.month)[1]
    elapsed = (end - start).days + 1
    prev_end_of_month = start - timedelta(days=1)
    prev_start = prev_end_of_month.replace(day=1)
    prev_end = min(prev_start + (end - start), prev_end_of_month)
    return start, end, prev_start, prev_end, elapsed, days_in_month


def _judge(actual: float, target: float, higher_is_better: bool, tolerance: float) -> State:
    if higher_is_better:
        ratio = actual / target
    else:
        ratio = target / actual if actual else 0.0
    if ratio >= 1:
        return "on_track"
    return "at_risk" if ratio >= 1 - tolerance else "off_track"


async def progress(session: AsyncSession, scope: service.Scope) -> dict[str, Any]:
    """Month-to-date results against every target that is set."""
    tg = await targets.get(session, scope.workspace_id)
    today = min((dates.account_today(a.time_zone) for a in scope.accounts), default=None)
    if today is None:
        return {"is_set": tg["is_set"], "objective": tg["objective"], "lines": [], "period": None}
    start, end, ps, pe, elapsed, days = _month_window(today)
    month = dataclasses.replace(scope, start=start, end=end)
    summary = await service.compare(session, month, ps, pe)
    currency = summary["currency"]
    totals = summary["totals"] or {}
    cur = lambda k: _f((totals.get(k) or {}).get("current"))  # noqa: E731
    prev = lambda k: _f((totals.get(k) or {}).get("previous"))  # noqa: E731
    same_currency = bool(tg.get("currency")) and tg.get("currency") == currency
    outcomes = await outcome_totals(session, month)
    prev_outcomes = await outcome_totals(session, dataclasses.replace(scope, start=ps, end=pe))
    pace = days / elapsed

    spend = cur("cost")
    conv = cur("conversions")
    value = cur("conversions_value")
    clicks = cur("clicks")
    leads = sum(outcomes[o]["conversions"] for o in LEAD_OUTCOMES) if outcomes is not None else None
    lines: list[dict[str, Any]] = []

    def line(  # noqa: PLR0913
        key,
        label,
        unit,
        target,
        actual,
        *,
        higher=True,
        projected=None,
        reason=None,
        tolerance=0.1,
        basis="month_to_date",
    ):
        state: State
        if reason:
            state = "unavailable"
        elif actual is None:
            state, reason = "no_data", "No data for this month yet."
        elif unit == "pct":  # growth: compare points, the target may be 0 or negative
            gap = actual - float(target)
            state = "on_track" if gap >= 0 else "at_risk" if gap >= -5 else "off_track"
        else:
            judged = projected if projected is not None else actual
            state = _judge(judged, float(target), higher, tolerance)
        lines.append(
            {
                "key": key,
                "label": label,
                "unit": unit,
                "target": float(target),
                "actual": actual,
                "projected": projected,
                "higher_is_better": higher,
                "state": state,
                "reason": reason,
                "basis": basis,
            }
        )

    def money_reason(field: str) -> str | None:
        if summary["totals"] is None and len(summary["results"]) > 1:
            return "Accounts use different currencies, so money totals can't be combined."
        if not same_currency:
            return f"Target is in {tg.get('currency') or 'no currency'}; figures are in {currency}."
        return None

    if tg.get("monthly_budget") is not None:
        line(
            "monthly_budget",
            "Spend vs monthly budget",
            "money",
            tg["monthly_budget"],
            spend,
            higher=False,
            projected=spend * pace if spend is not None else None,
            reason=money_reason("monthly_budget"),
            tolerance=0.1,
            basis="projected",
        )
    if tg.get("target_roas") is not None:
        roas = value / spend if spend and value is not None else None
        line("target_roas", "ROAS (Google-reported value)", "ratio", tg["target_roas"], roas)
    if tg.get("target_cpa") is not None:
        cpa = spend / conv if spend is not None and conv else None
        line(
            "target_cpa",
            "Cost per conversion",
            "money",
            tg["target_cpa"],
            cpa,
            higher=False,
            reason=money_reason("target_cpa"),
        )
    if tg.get("target_cpl") is not None:
        reason = money_reason("target_cpl") or (
            "Map your conversion actions to see leads." if leads is None else None
        )
        cpl = spend / leads if spend is not None and leads else None
        line(
            "target_cpl",
            "Cost per lead",
            "money",
            tg["target_cpl"],
            cpl,
            higher=False,
            reason=reason,
        )
    if tg.get("monthly_leads") is not None:
        line(
            "monthly_leads",
            "Leads this month",
            "count",
            tg["monthly_leads"],
            leads,
            projected=leads * pace if leads is not None else None,
            basis="projected",
            reason="Map your conversion actions to see leads." if leads is None else None,
        )
    if tg.get("monthly_conversions") is not None:
        line(
            "monthly_conversions",
            "Conversions this month",
            "count",
            tg["monthly_conversions"],
            conv,
            projected=conv * pace if conv is not None else None,
            basis="projected",
        )
    if tg.get("monthly_conversion_value") is not None:
        line(
            "monthly_conversion_value",
            "Conversion value this month (Google-reported)",
            "money",
            tg["monthly_conversion_value"],
            value,
            projected=value * pace if value is not None else None,
            basis="projected",
            reason=money_reason("monthly_conversion_value"),
        )
    if tg.get("monthly_revenue") is not None:
        store_sales = await sales.summary(
            session, scope.workspace_id, start, end, include_daily=False, products_limit=1
        )
        entries = store_sales["currencies"]
        revenue = reason = None
        if not store_sales["stores"]:
            reason = (
                "Connect your Shopify store to track revenue. "
                "Google's conversion value is not revenue."
            )
        elif len(entries) != 1:
            reason = "Stores use different currencies, so revenue can't be combined."
        elif entries[0]["currency"] != tg.get("currency"):
            reason = (
                f"Target is in {tg.get('currency') or 'no currency'}; "
                f"store sales are in {entries[0]['currency']}."
            )
        else:
            revenue = _f(entries[0]["totals"]["net_sales"])
        line(
            "monthly_revenue",
            "Net sales this month (Shopify)",
            "money",
            tg["monthly_revenue"],
            revenue,
            projected=revenue * pace if revenue is not None else None,
            basis="projected",
            reason=reason,
        )
    if tg.get("monthly_clicks") is not None:
        line(
            "monthly_clicks",
            "Clicks this month",
            "count",
            tg["monthly_clicks"],
            clicks,
            projected=clicks * pace if clicks is not None else None,
            basis="projected",
        )
    if tg.get("target_cpc") is not None:
        cpc = spend / clicks if spend is not None and clicks else None
        line(
            "target_cpc",
            "Cost per click",
            "money",
            tg["target_cpc"],
            cpc,
            higher=False,
            reason=money_reason("target_cpc"),
        )
    if tg.get("growth_pct") is not None:
        outcome = tg.get("primary_outcome") or "any"
        if outcome == "any":
            now_v, before_v, reason = conv, prev("conversions"), None
        elif outcomes is None:
            now_v = before_v = None
            reason = "Map your conversion actions to measure growth in this outcome."
        else:
            group = LEAD_OUTCOMES if outcome == "lead" else {outcome}
            now_v = sum(outcomes[o]["conversions"] for o in group)
            before_v = (
                sum(prev_outcomes[o]["conversions"] for o in group) if prev_outcomes else None
            )
            reason = None
        growth = (now_v - before_v) / before_v * 100 if now_v is not None and before_v else None
        if reason is None and before_v == 0:
            reason = "Nothing to compare with in the same days of last month."
        line(
            "growth_pct",
            f"Growth in {targets.PRIMARY_OUTCOMES[outcome].lower()} vs last month",
            "pct",
            tg["growth_pct"],
            growth,
            reason=reason,
            basis="vs_same_days_last_month",
        )

    return {
        "is_set": tg["is_set"],
        "objective": tg["objective"],
        "primary_outcome": tg.get("primary_outcome"),
        "currency": currency,
        "target_currency": tg.get("currency"),
        "period": {
            "start": start.isoformat(),
            "end": end.isoformat(),
            "days_elapsed": elapsed,
            "days_in_month": days,
        },
        "previous_period": {"start": ps.isoformat(), "end": pe.isoformat()},
        "outcomes_mapped": outcomes is not None,
        "leads": leads,
        # Month-to-date figures in `currency` (None when accounts mix currencies).
        "month": {
            k: {"current": cur(k), "previous": prev(k)}
            for k in ("cost", "conversions", "conversions_value", "clicks", "impressions")
        },
        "lines": lines,
    }
