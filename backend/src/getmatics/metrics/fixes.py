"""Fix this week: the three most valuable things to fix, and whether each fix worked.

The list uses the insights rules (metrics/insights.py) on the last 28 complete days,
whatever period the page shows, so it doesn't change when somebody picks other dates.

  candidates   every action the rules support, ranked by the money at stake: ad spend
               without conversions (observed), or spend above the target or account
               average (an estimate). Actions without an amount (raise a budget) go last.
               The same spend is not listed twice: a flagged campaign hides its own
               searches, keywords and products, and a keyword and the searches it
               matched are one action.
  done         leaves the list, and its campaign, keywords, searches or products are
               measured from the next day on, for up to 28 days, against the 28 days
               before. After those 28 days the list judges them afresh.
  dismissed    leaves the list until somebody puts it back.

A result says what changed on the thing that was fixed. It doesn't prove the fix caused
the change, and lower spend is never called a saving. Days that aren't imported are not
counted as zero.

build() and its helpers are pure; `python -m getmatics.metrics.fixes < inputs.json` runs
them for the portal's demo server.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sys
import uuid
from datetime import date, timedelta
from typing import Any

from sqlalchemy import (
    Column,
    Date,
    DateTime,
    ForeignKey,
    String,
    Table,
    Uuid,
    and_,
    delete,
    func,
    insert,
    or_,
    select,
    text,
    tuple_,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.metrics import insights, service, targets
from getmatics.metrics.insights import RULES
from getmatics.sync import dates
from getmatics.sync import tables as t
from getmatics.tenancy.models import Base

workspace_fixes = Table(
    "workspace_fixes",
    Base.metadata,
    Column("id", Uuid, primary_key=True, default=uuid.uuid4),
    Column("workspace_id", Uuid, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
    Column("ad_account_id", Uuid, ForeignKey("ad_accounts.id", ondelete="CASCADE"), nullable=False),
    Column("kind", String(24), nullable=False),
    Column("status", String(16), nullable=False),  # done | dismissed
    Column("entities", JSONB, nullable=False),
    Column("snapshot", JSONB, nullable=False),
    Column("acted_on", Date, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("created_by", Uuid, ForeignKey("users.id")),
)

SHOW = 3
WINDOW_DAYS = 28  # whole weeks, long enough for a fair sample
GROUP_MAX = 10  # searches, keywords or products in one action
RESULT_DAYS = 90  # how long results stay on the card
RESULTS_MAX = 10

# Complete days after a fix before its first result, and before "not yet" can be said.
# Spend settles at once; conversions arrive up to 14 days late, so verdicts that rest on
# them wait longer.
FIRST_CHECK = {
    "tracking": 3,
    "search_terms": 7,
    "keywords": 7,
    "products": 7,
    "campaign_zero": 7,
    "campaign_low": 14,
    "raise_budget": 14,
}
FINAL_CHECK = {
    "tracking": 7,
    "search_terms": 7,
    "keywords": 7,
    "products": 21,
    "campaign_zero": 21,
    "campaign_low": 28,
    "raise_budget": 28,
}
SPEND_GONE = 0.8  # spend a day down by 80% or more: stopped
SPEND_HALVED = 0.5
REAL_CHANGE = 0.1  # smaller changes are noise
MIN_CONVERSIONS_AFTER = 5

REPORT = {"search_terms": "search_term_daily", "keywords": "keyword_daily"}
REPORT["products"] = "product_daily"  # everything else: campaign_daily


def _s(n: float) -> str:
    return "" if n == 1 else "s"


# --- the list (pure) --------------------------------------------------------------


def _token(kind: str, account: str, entity: list[Any]) -> str:
    family = "campaign" if kind in ("campaign_zero", "campaign_low") else kind
    return json.dumps([family, account, *entity], ensure_ascii=False)


def _flagged(ctx, camps) -> list[dict[str, Any]]:
    return [c for c in camps if c["verdict"] == "wasting" and c["active"]]


def _split_overlap(terms, keywords):
    """A keyword's clicks are also the clicks of the searches it matched. Per ad group
    keep the keyword or its searches, whichever explains the spend better."""
    keep_kw, drop_terms = [], set()
    for k in keywords:
        same = [
            i
            for i, s in enumerate(terms)
            if s["account"] == k["account"] and k["ad_group_id"] in (s.get("ad_group_ids") or [])
        ]
        if same and sum(terms[i]["cost"] for i in same) >= 0.5 * k["cost"]:
            continue
        keep_kw.append(k)
        drop_terms.update(same)
    return [s for i, s in enumerate(terms) if i not in drop_terms], keep_kw


def candidates(inp: dict[str, Any], skip: set[str] | None = None) -> list[dict[str, Any]]:
    """Every action worth taking, most money at stake first. ``skip``: tokens of things
    already done or dismissed."""
    skip = skip or set()
    if inp.get("totals") is None:
        return []
    ctx = insights._Ctx(inp)
    f = ctx.fmt
    platforms = inp.get("account_platforms") or {}
    names = inp.get("account_names") or {}
    out: list[dict[str, Any]] = []

    def add(kind, account, entities, **kw):
        tokens = [_token(kind, account, e) for e in entities]
        if any(k in skip for k in tokens):
            return
        digest = hashlib.sha256("\n".join([kind, *sorted(tokens)]).encode()).hexdigest()
        out.append(
            {
                "key": digest[:20],
                "kind": kind,
                "account": account,
                # Named only when there are several accounts to tell apart.
                "account_name": names.get(account) or account if len(platforms) > 1 else None,
                "platform": platforms.get(account, "google_ads"),
                "currency": inp.get("currency"),
                "window": {"start": ctx.start, "end": ctx.end},
                "items": [],
                "bar": {},
                "campaign": None,
                "entities": entities,
                "tokens": tokens,
                **kw,
            }
        )

    # 1. Conversion tracking: nothing else can be judged while it is broken.
    daily: dict[str, list[dict[str, Any]]] = {}
    for d in inp.get("account_daily") or []:
        daily.setdefault(d["account"], []).append(d)
    gap = RULES["tracking_gap_days"]
    broken: set[str] = set()
    for account, days in daily.items():
        days.sort(key=lambda d: d["date"])
        meta = platforms.get(account) == "meta_ads"
        where = (
            "In Meta Events Manager, check that your pixel and Conversions API still receive "
            "events."
            if meta
            else "In Google Ads, open Goals > Conversions and check that each primary action "
            "still records conversions."
        )
        action = f"{where} Also check whether your website, checkout or form changed."
        cost = sum(d["cost"] for d in days)
        if ctx.tracking_missing:
            if cost > 0:
                broken.add(account)
                add(
                    "tracking",
                    account,
                    [["all"]],
                    title="Check conversion tracking",
                    detail=f"{f.money(cost)} spent and no conversions recorded at all.",
                    action=action,
                    amount=round(cost, 2),
                    amount_note="spent, no conversions recorded",
                    confidence="high",
                    bar={"daily_conversions": None},
                )
            continue
        last, before = days[-gap:], days[:-gap]
        if len(before) < 7 or last[-1]["date"] != ctx.end:
            continue
        rate = sum(d["conversions"] for d in before) / len(before)
        if rate >= RULES["tracking_gap_min_daily"] and all(
            d["cost"] > 0 and d["conversions"] == 0 for d in last
        ):
            broken.add(account)
            spent = sum(d["cost"] for d in last)
            add(
                "tracking",
                account,
                [["all"]],
                title="Check conversion tracking",
                detail=f"No conversions for {gap} days, after about {f.num(rate)} a day. "
                "Tracking may have broken, or late conversions haven't arrived yet.",
                action=action,
                amount=round(spent, 2),
                amount_note=f"spent in those {gap} days",
                confidence="medium",
                bar={"daily_conversions": rate},
            )
    if ctx.tracking_missing:
        return sorted(out, key=lambda c: -c["amount"])

    # 2. Campaigns that don't convert, or return well below the target or average.
    camps = insights._classify(ctx)
    cpa_bar = RULES["zero_conversion_cpa_multiple"] * (ctx.target_cpa or ctx.cpa or 0)
    for c in _flagged(ctx, camps):
        title, action, _ = insights.campaign_advice(ctx, c)
        zero = c["issue"] == "no_conversions"
        if not zero and not c["wasted"]:
            continue
        if ctx.has_target:
            # Same line as the rule that flagged it: within 20% of the target.
            eff_bar = RULES["below_target_ratio"] * ctx.target_eff
        elif ctx.use_value:
            eff_bar = RULES["low_roas_ratio"] * ctx.overall_eff
        else:
            eff_bar = ctx.overall_eff / RULES["high_cpa_ratio"] if ctx.overall_eff else None
        add(
            "campaign_zero" if zero else "campaign_low",
            c["account"],
            [[c["campaign_id"]]],
            title=title,
            detail=" ".join(c["reasons"]),
            action=action,
            amount=c["cost"] if zero else c["wasted"],
            amount_note="spent, no conversions"
            if zero
            else f"over {'your target' if ctx.has_target else 'the account average'} (estimate)",
            confidence=c["confidence"],
            bar={"cost_per_conversion": cpa_bar, "efficiency": eff_bar, "value": ctx.use_value},
            campaign=c["campaign_id"],
        )

    # 3. Searches, keywords and products that take clicks and bring nothing.
    floor = max(ctx.target_cpa or ctx.cpa or 0, 0.005 * ctx.cost)

    def wasteful(key: str) -> list[dict[str, Any]]:
        return [r for r in inp.get(key) or [] if r["cost"] >= floor]

    term_id = lambda r: [r["campaign_id"], r["search_term"]]  # noqa: E731
    kw_id = lambda r: [r["ad_group_id"], r["criterion_id"]]  # noqa: E731
    prod_id = lambda r: [r["product_item_id"]]  # noqa: E731
    # Before leaving out what is done or dismissed: a paused keyword's searches must not
    # come back as a new fix.
    terms, keywords = _split_overlap(wasteful("zero_terms"), wasteful("zero_keywords"))
    groups = (
        (
            "search_terms",
            terms,
            term_id,
            lambda r: r["search_term"],
            ("Block the search “{}”", "Block {} searches that don't convert"),
            "Add as negative keywords the ones that don't fit what you sell. Keep any that "
            "describe your products, and check their landing page instead.",
        ),
        (
            "keywords",
            keywords,
            kw_id,
            lambda r: r.get("keyword") or "Keyword",
            ("Pause the keyword “{}”", "Pause {} keywords that don't convert"),
            "Pause them, or tighten the match type if some of their searches fit what you sell.",
        ),
        (
            "products",
            wasteful("zero_products"),
            prod_id,
            lambda r: r.get("product_title") or r["product_item_id"],
            ("Check price and stock on {}", "Check price and stock on {} products"),
            "Compare the price, stock and photos with competitors. If it still doesn't sell, "
            "exclude it from your Shopping ads or give it a smaller budget.",
        ),
    )
    for kind, rows, entity, label, (one, many), action in groups:
        by_account: dict[str, list[dict[str, Any]]] = {}
        for r in sorted(rows, key=lambda r: -r["cost"]):
            if _token(kind, r["account"], entity(r)) in skip:
                continue
            by_account.setdefault(r["account"], []).append(r)
        for account, rs in by_account.items():
            if account in broken:
                continue  # clicks without conversions prove nothing without tracking
            rs = rs[:GROUP_MAX]
            clicks = sum(r["clicks"] for r in rs)
            add(
                kind,
                account,
                [entity(r) for r in rs],
                title=one.format(label(rs[0])) if len(rs) == 1 else many.format(len(rs)),
                detail=(
                    f"“{label(rs[0])}” and {len(rs) - 1} more took {f.num(clicks)} clicks, "
                    if len(rs) > 1
                    else f"{f.num(clicks)} click{_s(clicks)}, "
                )
                + "but no conversions.",
                action=action,
                amount=round(sum(r["cost"] for r in rs), 2),
                amount_note="spent, no conversions",
                confidence=ctx.confidence(clicks=clicks),
                items=[{"label": label(r), "value": f.money(r["cost"])} for r in rs]
                if len(rs) > 1
                else [],
                bar={"cost_per_conversion": cpa_bar},
            )

    # 4. Room to grow: no money is being lost, so these have no amount and come last.
    out.sort(key=lambda c: -c["amount"])
    limited = [c for c in camps if c["budget_limited"]] if ctx.enough else []
    limited.sort(key=lambda c: -(c["conversions_value"] if ctx.use_value else c["conversions"]))
    for c in limited:
        if c["account"] in broken:
            continue
        lost = f.pct(c["search_budget_lost_impression_share"])
        result = ctx.eff_label(c["cost"], c["conversions"], c["conversions_value"])
        add(
            "raise_budget",
            c["account"],
            [[c["campaign_id"]]],
            title=f"Raise the budget of “{c['campaign']}”"
            if ctx.has_target
            else f"Consider a bigger budget for “{c['campaign']}”",
            detail=(
                f"It meets your target ({result})"
                if ctx.has_target
                else f"It does better than your account average ({result})"
            )
            + f", but misses {lost} of its searches because the budget runs out.",
            action="Raise the daily budget in small steps and check that the results hold."
            if ctx.has_target
            else "Set a target first to confirm it is good for your business. If it is, raise "
            "the daily budget in small steps.",
            amount=None,
            amount_note="Room to grow",
            confidence=c["confidence"],
            bar={"efficiency": ctx.target_eff, "value": ctx.use_value},
            campaign=c["campaign_id"],
        )
    return out


# --- did it work? (pure) ----------------------------------------------------------


def judge(
    snap: dict[str, Any],
    acted_on: date,
    today: date,
    before: dict[str, float] | None,
    after: dict[str, float] | None,
) -> dict[str, Any]:
    """``before`` and ``after``: {days, cost, conversions, value} over imported days.
    None when the account's figures can't be read any more."""
    kind, bar = snap["kind"], snap.get("bar") or {}
    f = insights._Fmt(snap.get("currency"))
    first, final = FIRST_CHECK[kind], FINAL_CHECK[kind]
    check_on = acted_on + timedelta(days=first + 1)

    def out(state: str, detail: str = "") -> dict[str, Any]:
        settled = today > acted_on + timedelta(days=WINDOW_DAYS + RULES["conversion_lag_days"])
        return {
            "state": state,
            "detail": detail,
            "check_on": check_on.isoformat() if state == "checking" and today < check_on else None,
            "days": int((after or {}).get("days") or 0),
            "may_change": state in ("partly", "not_yet") and not settled,
        }

    if before is None or after is None or not before["days"]:
        return out(
            "unavailable",
            "This ad account is no longer imported here, so the result can't be measured.",
        )
    if after["days"] < first:
        late = today >= check_on
        return out("checking", "Waiting for the latest days to be imported." if late else "")

    days = after["days"]
    was, now = before["cost"] / before["days"], after["cost"] / days
    drop = 1 - now / was if was else 0.0
    spend = f"{f.money(was)} to {f.money(now)} a day"
    less = (
        f"Spend went from {spend}: {f.money((was - now) * days)} less over {days} days than "
        "at the old rate."
    )

    if kind == "tracking":
        rate_before = bar.get("daily_conversions")
        rate = after["conversions"] / days
        if after["conversions"] > 0 and rate >= 0.5 * (rate_before or 0):
            return out("worked", f"Conversions are recorded again: about {f.num(rate)} a day.")
        if after["cost"] <= 0:
            return out("unclear", "The ads haven't run since, so there is nothing to check.")
        if after["conversions"] > 0:
            return out(
                "partly",
                f"Some conversions came back: about {f.num(rate)} a day, against "
                f"{f.num(rate_before)} before.",
            )
        return out(
            "not_yet" if days >= final else "checking",
            f"Still no conversions, after {f.money(after['cost'])} more spend.",
        )

    if kind == "raise_budget":
        conv_was, conv_now = before["conversions"] / before["days"], after["conversions"] / days
        eff_was, eff_now = _eff(bar, before), _eff(bar, after)
        conv = f"conversions from {f.num(conv_was)} to {f.num(conv_now)} a day"
        if now < was * (1 + REAL_CHANGE):
            return out("not_yet", f"Spend hasn't gone up: {spend}.")
        holds = eff_now is not None and eff_now >= (bar.get("efficiency") or 0.8 * (eff_was or 0))
        if conv_now >= conv_was * (1 + REAL_CHANGE) and holds:
            return out("worked", f"Spend went from {spend}, and {conv}.")
        return out(
            "not_yet" if days >= final else "checking",
            f"Spend went from {spend}, and {conv}"
            + ("." if holds else f". {_eff_text(f, bar, before, after)}."),
        )

    if drop >= SPEND_GONE:
        return out("worked", less)

    if kind == "campaign_low":
        eff_was, eff_now = _eff(bar, before), _eff(bar, after)
        changed = _eff_text(f, bar, before, after)
        if after["conversions"] < MIN_CONVERSIONS_AFTER:
            return out(
                "unclear" if days >= final else "checking",
                f"Only {f.num(after['conversions'])} conversion{_s(after['conversions'])} "
                "since, too few to judge.",
            )
        gain = eff_now / eff_was - 1 if eff_was and eff_now else 0.0
        if gain >= REAL_CHANGE:
            passes = eff_now >= (bar.get("efficiency") or 0)
            return out(
                "worked" if passes else "partly",
                f"{changed}." if passes else f"{changed}. Better, but still well below the rest.",
            )
        return out("not_yet" if days >= final else "checking", f"{changed}.")

    # Searches, keywords, products and campaigns that brought no conversions.
    if after["conversions"] >= 1:
        cpa = after["cost"] / after["conversions"]
        got = f"{f.num(after['conversions'])} conversion{_s(after['conversions'])}"
        if cpa <= (bar.get("cost_per_conversion") or 0):
            return out("worked", f"It converts now: {got} at {f.money(cpa)} each.")
        if drop < SPEND_HALVED:
            return out(
                "partly" if days >= final else "checking",
                f"{got} since, but at {f.money(cpa)} each that is still expensive.",
            )
    if drop >= SPEND_HALVED:
        return out("partly", less)
    return out(
        "not_yet" if days >= final else "checking",
        f"Still spending {f.money(now)} a day, against {f.money(was)} before.",
    )


def _eff(bar: dict[str, Any], x: dict[str, float]) -> float | None:
    """Higher is better: ROAS, or conversions per unit of spend."""
    return (x["value"] if bar.get("value") else x["conversions"]) / x["cost"] if x["cost"] else None


def _eff_text(f, bar: dict[str, Any], before: dict[str, float], after: dict[str, float]) -> str:
    if bar.get("value"):
        return f"ROAS went from {f.x(_eff(bar, before))} to {f.x(_eff(bar, after))}"
    cpa = [x["cost"] / x["conversions"] if x["conversions"] else None for x in (before, after)]
    return f"Cost per conversion went from {f.money(cpa[0])} to {f.money(cpa[1])}"


# --- the card (pure) --------------------------------------------------------------

_SAVED = ("title", "account_name", "amount", "amount_note", "currency")
_PUBLIC = (
    "key",
    "kind",
    "account",
    "account_name",
    "platform",
    "currency",
    "title",
    "detail",
    "action",
    "amount",
    "amount_note",
    "confidence",
    "items",
    "campaign",
)


def _public(c: dict[str, Any]) -> dict[str, Any]:
    return {k: c.get(k) for k in _PUBLIC}


def _hides(act: dict[str, Any], today: date) -> bool:
    """Dismissed things stay off the list until put back, except a tracking warning: a
    later break is a new problem. Done things stay off until the 28 days the list looks
    at start after the fix."""
    if act["status"] == "dismissed" and act["snapshot"]["kind"] != "tracking":
        return True
    return today <= act["acted_on"] + timedelta(days=WINDOW_DAYS)


def skipped(acts: list[dict[str, Any]], today: date) -> set[str]:
    return {token for a in acts if _hides(a, today) for token in a["snapshot"]["tokens"]}


def build(
    inp: dict[str, Any], acts: list[dict[str, Any]], measured: dict[str, tuple[Any, Any]]
) -> dict[str, Any]:
    """``acts``: saved rows, newest first; ``measured``: row id -> (before, after)."""
    today = date.fromisoformat(inp["today"])
    found = candidates(inp, skipped(acts, today))
    results, dismissed, seen = [], [], set()
    for a in acts:
        row = {
            "id": str(a["id"]),
            **{k: a["snapshot"].get(k) for k in _SAVED},
            "acted_on": a["acted_on"].isoformat(),
        }
        if a["status"] == "dismissed":
            if _hides(a, today):
                dismissed.append(row)
            continue
        tokens = set(a["snapshot"]["tokens"])
        if tokens <= seen or (today - a["acted_on"]).days > RESULT_DAYS:
            continue  # done again later: only the newest attempt is shown
        seen |= tokens
        if len(results) < RESULTS_MAX:
            verdict = judge(a["snapshot"], a["acted_on"], today, *measured[str(a["id"])])
            results.append({**row, "result": verdict})
    return {
        "status": "ok"
        if inp.get("totals") is not None
        else "mixed_currency"
        if inp.get("mixed_currency")
        else "no_data",
        "window": inp["period"],
        "currency": inp.get("currency"),
        "fixes": [_public(c) for c in found[:SHOW]],
        "more": max(0, len(found) - SHOW),
        "results": results,
        "dismissed": dismissed,
        "notes": inp.get("notes") or [],
    }


# --- reading the figures ----------------------------------------------------------


def _live(column) -> Any:
    return or_(column.is_(None), column.in_(("ENABLED", "UNKNOWN")))


async def _zero_rows(
    session: AsyncSession, scope: service.Scope, kind: str, flagged: list[int]
) -> list[dict[str, Any]]:
    """Searches, keywords or products with spend and no conversions, biggest first.
    Spend in paused or already flagged campaigns doesn't count, but a conversion there
    does: such a search or product does sell."""
    fact = {
        "search_terms": t.search_term_daily,
        "keywords": t.keyword_daily,
        "products": t.product_daily,
    }[kind]
    camp = t.campaigns.alias("c")
    joins = fact.outerjoin(
        camp,
        and_(
            camp.c.ad_account_id == fact.c.ad_account_id, camp.c.campaign_id == fact.c.campaign_id
        ),
    )
    counted = and_(_live(camp.c.status), fact.c.campaign_id.not_in(flagged))
    where: list[Any] = []
    if kind == "search_terms":
        group = [fact.c.campaign_id, fact.c.search_term]
        labels = [func.array_agg(fact.c.ad_group_id.distinct()).label("ad_group_ids")]
    elif kind == "keywords":
        kw = t.keywords.alias("kw")
        ag = t.ad_groups.alias("ag")
        joins = joins.outerjoin(
            kw,
            and_(
                kw.c.ad_account_id == fact.c.ad_account_id,
                kw.c.ad_group_id == fact.c.ad_group_id,
                kw.c.criterion_id == fact.c.criterion_id,
            ),
        ).outerjoin(
            ag,
            and_(
                ag.c.ad_account_id == fact.c.ad_account_id, ag.c.ad_group_id == fact.c.ad_group_id
            ),
        )
        group = [fact.c.ad_group_id, fact.c.criterion_id]
        labels = [func.max(kw.c.text).label("keyword")]
        where = [_live(kw.c.status), _live(ag.c.status)]
    else:
        group = [fact.c.product_item_id]
        labels = [func.max(fact.c.product_title).label("product_title")]
    cost = func.coalesce(func.sum(fact.c.cost_micros).filter(counted), 0)
    clicks = func.coalesce(func.sum(fact.c.clicks).filter(counted), 0)
    rows = await session.execute(
        select(fact.c.ad_account_id, *group, *labels, cost.label("cost"), clicks.label("clicks"))
        .select_from(joins)
        .where(
            fact.c.workspace_id == scope.workspace_id,
            fact.c.ad_account_id.in_(scope.ids),
            fact.c.date.between(scope.start, scope.end),
            *where,
        )
        .group_by(fact.c.ad_account_id, *group)
        .having(and_(func.sum(fact.c.conversions) == 0, cost > 0))
        .order_by(cost.desc())
        .limit(service.MAX_LIMIT)
    )
    out = []
    for r in rows.mappings():
        d = dict(r)
        account = scope.by_id(d.pop("ad_account_id"))
        out.append(
            {
                **d,
                "account": account.customer_id,
                "cost": float(d["cost"]) / 1_000_000,
                "clicks": int(d["clicks"]),
            }
        )
    return out


async def gather(
    session: AsyncSession, scope: service.Scope, platform: str | None = None
) -> dict[str, Any]:
    """The insights inputs the list needs, for the last 28 complete days."""
    today = insights.account_today(scope)
    end = today - timedelta(days=1)
    scope = dataclasses.replace(scope, start=end - timedelta(days=WINDOW_DAYS - 1), end=end)
    prev_start, prev_end = insights._prev(scope.start, scope.end)
    summary = await service.compare(session, scope, prev_start, prev_end)
    plain = insights._plain
    quality_ = plain(summary["data_quality"])
    out = {
        "today": today.isoformat(),
        "currency": summary["currency"],
        "period": {"start": scope.start.isoformat(), "end": scope.end.isoformat()},
        "totals": plain(summary["totals"]),
        "mixed_currency": summary["totals"] is None and len(summary["results"]) > 1,
        "ad_platforms": [platform] if platform else sorted(scope.platforms),
        "account_platforms": {a.customer_id: a.platform for a in scope.accounts},
        "account_names": {a.customer_id: a.name for a in scope.accounts},
        "targets": plain(
            targets.for_insights(
                await targets.get(session, scope.workspace_id), summary["currency"]
            )
        ),
        "data_quality": quality_,
        "notes": [w for w in quality_["warnings"] if "missing" in w or "import" in w],
    }
    if summary["totals"] is None:
        return out
    out["campaigns"] = plain(
        (await service.ranked(session, scope, "campaign", limit=service.MAX_LIMIT))["results"]
    )
    out["account_daily"] = [
        {
            "account": r["account"],
            "date": r["period"],
            "cost": float(r["cost"] or 0),
            "conversions": float(r["conversions"] or 0),
        }
        for r in plain((await service.trend(session, scope, "day"))["results"])
    ]
    ctx = insights._Ctx(out)
    if ctx.tracking_missing:
        return out
    flagged = [c["campaign_id"] for c in _flagged(ctx, insights._classify(ctx))]
    out["zero_terms"] = await _zero_rows(session, scope, "search_terms", flagged)
    out["zero_keywords"] = await _zero_rows(session, scope, "keywords", flagged)
    out["zero_products"] = await _zero_rows(session, scope, "products", flagged)
    return out


async def _acts(session: AsyncSession, workspace_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = await session.execute(
        select(workspace_fixes)
        .where(workspace_fixes.c.workspace_id == workspace_id)
        .order_by(workspace_fixes.c.created_at.desc(), workspace_fixes.c.id)
    )
    return [dict(r) for r in rows.mappings()]


async def _measure(
    session: AsyncSession, scope: service.Scope, act: dict[str, Any], today: date
) -> tuple[dict[str, float] | None, dict[str, float] | None]:
    """Figures for the fixed thing itself, before and after, over imported days only."""
    account = next((a for a in scope.accounts if a.id == act["ad_account_id"]), None)
    if account is None:
        return None, None
    kind, entities = act["kind"], act["entities"]
    report = REPORT.get(kind, "campaign_daily")
    cov = (
        await session.execute(
            select(t.data_coverage).where(
                t.data_coverage.c.ad_account_id == account.id, t.data_coverage.c.report == report
            )
        )
    ).first()
    if cov is None:
        return None, None
    # A day counts once it was imported after it had ended.
    complete = dates.account_today(account.time_zone, cov.last_synced_at) - timedelta(days=1)
    window = act["snapshot"]["window"]
    b_start = max(date.fromisoformat(window["start"]), cov.first_date)
    b_end = min(date.fromisoformat(window["end"]), cov.last_date, complete)
    a_start = act["acted_on"] + timedelta(days=1)
    a_end = min(
        act["acted_on"] + timedelta(days=WINDOW_DAYS),
        today - timedelta(days=1),
        cov.last_date,
        complete,
    )
    if kind == "search_terms":
        fact = t.search_term_daily
        which = tuple_(fact.c.campaign_id, fact.c.search_term).in_([tuple(e) for e in entities])
    elif kind == "keywords":
        fact = t.keyword_daily
        which = tuple_(fact.c.ad_group_id, fact.c.criterion_id).in_([tuple(e) for e in entities])
    elif kind == "products":
        fact = t.product_daily
        which = fact.c.product_item_id.in_([e[0] for e in entities])
    else:
        fact = t.campaign_daily
        which = (
            text("true") if kind == "tracking" else fact.c.campaign_id.in_([e[0] for e in entities])
        )

    async def total(start: date, end: date) -> dict[str, float]:
        days = max(0, (end - start).days + 1)
        if not days:
            return {"days": 0, "cost": 0.0, "conversions": 0.0, "value": 0.0}
        r = (
            await session.execute(
                select(
                    func.coalesce(func.sum(fact.c.cost_micros), 0),
                    func.coalesce(func.sum(fact.c.conversions), 0),
                    func.coalesce(func.sum(fact.c.conversions_value), 0),
                ).where(
                    fact.c.workspace_id == scope.workspace_id,
                    fact.c.ad_account_id == account.id,
                    fact.c.date.between(start, end),
                    which,
                )
            )
        ).one()
        return {
            "days": days,
            "cost": float(r[0]) / 1_000_000,
            "conversions": float(r[1]),
            "value": float(r[2]),
        }

    return await total(b_start, b_end), await total(a_start, a_end)


# --- API ---------------------------------------------------------------------------


async def listing(
    session: AsyncSession,
    scope: service.Scope,
    platform: str | None = None,
    filtered: bool = False,
) -> dict[str, Any]:
    """``filtered``: the person picked an account or platform, so fixes on others are
    left out instead of shown as not measurable."""
    inp = await gather(session, scope, platform)
    acts = await _acts(session, scope.workspace_id)
    if filtered:
        ids = set(scope.ids)
        acts = [a for a in acts if a["ad_account_id"] in ids]
    today = date.fromisoformat(inp["today"])
    measured = {
        str(a["id"]): await _measure(session, scope, a, today)
        for a in acts
        if a["status"] == "done" and (today - a["acted_on"]).days <= RESULT_DAYS
    }
    return build(inp, acts, measured)


async def act(
    session: AsyncSession,
    scope: service.Scope,
    user_id: uuid.UUID,
    key: str,
    status: str,
    platform: str | None = None,
) -> str | None:
    """Mark a fix from the current list done or dismissed. The figures saved are the
    server's own. Returns its title, or None when the list no longer has it."""
    # One change at a time per workspace, so a double click saves one row.
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"fixes:{scope.workspace_id}"},
    )
    inp = await gather(session, scope, platform)
    today = date.fromisoformat(inp["today"])
    skip = skipped(await _acts(session, scope.workspace_id), today)
    found = next((c for c in candidates(inp, skip) if c["key"] == key), None)
    if found is None:
        return None
    account = next(a for a in scope.accounts if a.customer_id == found["account"])
    await session.execute(
        insert(workspace_fixes).values(
            id=uuid.uuid4(),
            workspace_id=scope.workspace_id,
            ad_account_id=account.id,
            kind=found["kind"],
            status=status,
            entities=found["entities"],
            snapshot={k: v for k, v in found.items() if k != "entities"},
            acted_on=today,
            created_by=user_id,
        )
    )
    return found["title"]


async def restore(session: AsyncSession, workspace_id: uuid.UUID, fix_id: uuid.UUID) -> str | None:
    """Undo "done" or "dismissed": the fix can come back on the list."""
    snap = await session.scalar(
        delete(workspace_fixes)
        .where(workspace_fixes.c.workspace_id == workspace_id, workspace_fixes.c.id == fix_id)
        .returning(workspace_fixes.c.snapshot)
    )
    return snap["title"] if snap else None


if __name__ == "__main__":  # demo server: {inputs, acts, measured} -> the card
    req = json.load(sys.stdin)
    if req.get("candidates"):  # what "done" would save, internals included
        print(json.dumps(candidates(req["inputs"])))
    else:
        saved = [{**a, "acted_on": date.fromisoformat(a["acted_on"])} for a in req["acts"]]
        print(json.dumps(build(req["inputs"], saved, req["measured"])))
