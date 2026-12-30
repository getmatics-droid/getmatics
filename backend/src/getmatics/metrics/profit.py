"""Estimated profit of a store: one definition for the whole app.

  profit from orders = net sales - product cost - ad spend
                       + shipping paid by customers - shipping paid to the courier
                       - payment fees
  estimated profit   = profit from orders - fixed monthly costs

Payment fees, courier cost and fixed costs are entered by the owner (metrics/costs.py).
A cost that is not entered is left out and named in ``basis``. In detail:
  product cost    units x Shopify "cost per item". Sales of products without a cost use
                  the owner's average margin; then more than 10% of sales being filled in
                  this way makes the result a "rough" estimate. Without a margin, profit
                  is shown only when at least 90% of product sales have a cost.
  shipping        courier cost per order x orders. The shipping customers paid counts
                  only together with it, otherwise it would look like pure profit.
  payment fees    percent x (products after discounts + shipping, without tax) + amount
                  per order. Refunds do not lower them: processors keep the fee.
  fixed costs     spread evenly over the days of each calendar month
Tax is left out. Each cost applies from its own start date.
"""

from __future__ import annotations

import calendar
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from getmatics.metrics.costs import Cost, Kind, in_force

COVERAGE_MIN = Decimal("0.9")
ZERO = Decimal(0)
CENT = Decimal("0.01")

LABELS = {
    "product_cost": "product cost",
    "ad_spend": "ad spend",
    "shipping": "shipping",
    "payment_fees": "payment fees",
    "fixed_costs": "fixed monthly costs",
}
ENTERED: dict[str, Kind] = {
    "shipping": "shipping",
    "payment_fees": "payment_fee",
    "fixed_costs": "fixed_monthly",
}


@dataclass(frozen=True)
class Day:
    """What one store day (or several stores in one currency) contributes."""

    date: date
    orders: int = 0
    products: Decimal = ZERO  # after discounts, before refunds
    shipping: Decimal = ZERO  # paid by customers
    line_net: Decimal = ZERO  # product sales by order line
    costed_net: Decimal = ZERO  # ... of products with a cost in Shopify
    known_cost: Decimal = ZERO
    uncosted_units: int = 0


def _money(v: Decimal) -> Decimal:
    return v.quantize(CENT, ROUND_HALF_UP)


def _join(words: list[str]) -> str:
    return " and ".join(filter(None, [", ".join(words[:-1]), words[-1]])) if words else ""


def _status(applied: list[tuple[date, bool]]) -> dict[str, Any]:
    """Whether a cost was in force on all, some or none of the days it matters."""
    on = [d for d, yes in applied if yes]
    if not on:
        return {"status": "no"}
    if len(on) == len(applied):
        return {"status": "yes"}
    return {"status": "partial", "since": on[0]}


def compute(
    start: date,
    end: date,
    days: list[Day],
    costs: list[Cost],
    net_sales: Decimal,
    ad_spend: Decimal | None,
    ad_spend_known: bool = True,
) -> dict[str, Any]:
    """``ad_spend_known``: False when there is ad spend in another currency, which is
    then left out and named."""
    # Product cost, with the average margin for products without a cost.
    line_net = sum((d.line_net for d in days), ZERO)
    costed = sum((d.costed_net for d in days), ZERO)
    product_cost = sum((d.known_cost for d in days), ZERO)
    by_margin = ZERO
    for d in days:
        margin = in_force(costs, "average_margin", d.date)
        if margin is not None:
            gap = d.line_net - d.costed_net
            by_margin += gap
            product_cost += gap * (1 - (margin.percent or ZERO) / 100)
    if line_net > 0:
        shopify_share, margin_share = costed / line_net, by_margin / line_net
    else:  # no product sales: nothing to cover, unless free items lack a cost
        shopify_share = ZERO if any(d.uncosted_units for d in days) else Decimal(1)
        margin_share = ZERO
    out: dict[str, Any] = {
        "status": "ok",
        "rough": False,
        "estimated_profit": None,
        "profit_from_orders": None,
        "margin": None,
        "lines": [],
        "included": {},
        "basis": None,
        "product_cost_shares": {
            "shopify": shopify_share.quantize(Decimal("0.0001")),
            "average_margin": margin_share.quantize(Decimal("0.0001")),
        },
    }
    if shopify_share + margin_share < COVERAGE_MIN:
        return {**out, "status": "needs_product_costs"}
    out["rough"] = shopify_share < COVERAGE_MIN

    ordered = [d for d in days if d.orders]
    last = [Day(end)]  # without orders, say whether the cost is set up at all

    def per_order(kind: Kind, amount: Callable[[Day, Cost], Decimal]) -> tuple[Decimal, dict]:
        total = ZERO
        applied = []
        for d in ordered or last:
            cost = in_force(costs, kind, d.date)
            applied.append((d.date, cost is not None))
            if cost is not None:
                total += amount(d, cost)
        return total, _status(applied)

    income, _ = per_order("shipping", lambda d, c: d.shipping)
    courier, shipping = per_order("shipping", lambda d, c: d.orders * (c.amount or ZERO))
    fees, payment = per_order(
        "payment_fee",
        lambda d, c: (
            (d.products + d.shipping) * (c.percent or ZERO) / 100 + d.orders * (c.amount or ZERO)
        ),
    )
    fixed = ZERO
    applied = []
    for n in range((end - start).days + 1):
        day = start + timedelta(days=n)
        cost = in_force(costs, "fixed_monthly", day)
        applied.append((day, cost is not None))
        if cost is not None:
            fixed += (cost.amount or ZERO) / calendar.monthrange(day.year, day.month)[1]

    included = {
        "product_cost": {"status": "yes"},
        "ad_spend": {"status": "yes" if ad_spend_known else "no"},
        "shipping": shipping,
        "payment_fees": payment,
        "fixed_costs": _status(applied),
    }

    # Rounded before adding, so the lines shown always add up to the profit shown.
    lines = [
        ("net_sales", net_sales, True),
        ("product_cost", -product_cost, True),
        ("ad_spend", -(ad_spend or ZERO), ad_spend_known),
        ("shipping_income", income, shipping["status"] != "no"),
        ("shipping_cost", -courier, shipping["status"] != "no"),
        ("payment_fees", -fees, payment["status"] != "no"),
        ("fixed_costs", -fixed, included["fixed_costs"]["status"] != "no"),
    ]
    out["lines"] = [{"key": k, "amount": _money(v)} for k, v, on in lines if on]
    profit = sum((x["amount"] for x in out["lines"]), ZERO)
    before_fixed = sum((x["amount"] for x in out["lines"] if x["key"] != "fixed_costs"), ZERO)
    return {
        **out,
        "estimated_profit": _money(profit),
        "profit_from_orders": _money(before_fixed),
        "margin": (profit / net_sales).quantize(Decimal("0.0001")) if net_sales else None,
        "included": included,
        "basis": _basis(included, out["rough"]),
    }


def _basis(included: dict[str, Any], rough: bool) -> str:
    on = [LABELS[k] for k, v in included.items() if v["status"] == "yes"]
    text = f"after {_join(on)}"
    for k, v in included.items():
        if v["status"] == "partial":
            text += f"; {LABELS[k]} only from {v['since']}"
    off = [LABELS[k] for k, v in included.items() if v["status"] == "no"]
    if off:
        text += f"; {_join(off)} not included"
    if rough:
        text += "; rough estimate, product cost uses your average margin"
    return text


def not_comparable(now: dict[str, Any], before: dict[str, Any]) -> str | None:
    """Why the change between two periods would mislead, or None when it is fair."""
    if now["status"] != "ok" or before["status"] != "ok":
        return "Profit can't be worked out for the earlier period."
    a = {k: v["status"] for k, v in now["included"].items()}
    b = {k: v["status"] for k, v in before["included"].items()}
    if a != b or "partial" in a.values():
        return "The two periods don't include the same costs."
    return None


if __name__ == "__main__":  # demo server: a list of periods on stdin -> profit of each
    import json
    import sys

    def _day(d: dict[str, Any]) -> Day:
        ints = {k: d[k] for k in ("orders", "uncosted_units")}
        money = {k: Decimal(str(v)) for k, v in d.items() if k not in (*ints, "date")}
        return Day(date=date.fromisoformat(d["date"]), **ints, **money)

    def _cost(c: dict[str, Any]) -> Cost:
        num = {k: None if c[k] is None else Decimal(str(c[k])) for k in ("amount", "percent")}
        first = c["start_date"]
        return Cost(c["kind"], date.fromisoformat(first) if first else None, **num)

    done = [
        compute(
            date.fromisoformat(r["start"]),
            date.fromisoformat(r["end"]),
            [_day(d) for d in r["days"]],
            [_cost(c) for c in r["costs"]],
            Decimal(str(r["net_sales"])),
            Decimal(str(r["ad_spend"])),
        )
        for r in json.load(sys.stdin)
    ]
    json.dump(
        {"periods": done, "not_comparable": not_comparable(*done)},
        sys.stdout,
        default=lambda v: float(v) if isinstance(v, Decimal) else str(v),
    )
