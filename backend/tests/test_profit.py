"""Estimated profit (metrics/profit.py) and the costs an owner enters (metrics/costs.py)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import text
from test_metrics import _user_id, client, seed_metrics  # noqa: F401

from getmatics.db import tenant_session
from getmatics.metrics.costs import Cost, in_force
from getmatics.metrics.profit import Day, compute, not_comparable

START, END = date(2026, 11, 1), date(2026, 11, 30)
# 200 orders: $10,000 of products, $1,000 shipping paid, every product with a cost.
MONTH = [Day(date(2026, 11, 10), 200, D(10000), D(1000), D(10000), D(10000), D(4000))]
ALL_COSTS = [
    Cost("payment_fee", None, D("0.30"), D("2.9")),
    Cost("shipping", None, D(8)),
    Cost("fixed_monthly", None, D(1200)),
]


def _run(costs, days=MONTH, start=START, end=END, net=D(10000), spend=D(2500), **kw):
    return compute(start, end, days, costs, net, spend, **kw)


def _lines(p):
    return {x["key"]: x["amount"] for x in p["lines"]}


def test_the_agreed_example():
    p = _run(ALL_COSTS)
    assert _lines(p) == {
        "net_sales": D(10000),
        "product_cost": D(-4000),
        "ad_spend": D(-2500),
        "shipping_income": D(1000),
        "shipping_cost": D(-1600),
        "payment_fees": D(-379),
        "fixed_costs": D(-1200),
    }
    assert p["profit_from_orders"] == D(2521) and p["estimated_profit"] == D(1321)
    assert p["estimated_profit"] == sum(_lines(p).values())
    assert not p["rough"] and "not included" not in p["basis"]


def test_blank_costs_are_left_out_and_named():
    p = _run([])
    assert p["estimated_profit"] == p["profit_from_orders"] == D(3500)
    # Shipping income without the courier cost would look like pure profit.
    assert set(_lines(p)) == {"net_sales", "product_cost", "ad_spend"}
    assert p["basis"] == (
        "after product cost and ad spend; shipping, payment fees and fixed monthly costs "
        "not included"
    )
    # An entered zero is a real zero: free delivery by the owner is included.
    p = _run([Cost("shipping", None, D(0))])
    assert p["included"]["shipping"]["status"] == "yes"
    assert p["estimated_profit"] == D(4500)


def test_fixed_costs_are_spread_by_day():
    week = _run([Cost("fixed_monthly", None, D(1200))], end=date(2026, 11, 7))
    assert _lines(week)["fixed_costs"] == D(-280)
    for month_end in (date(2026, 2, 28), date(2026, 12, 31)):  # any full month is the full cost
        p = _run(
            [Cost("fixed_monthly", None, D(1200))], start=month_end.replace(day=1), end=month_end
        )
        assert _lines(p)["fixed_costs"] == D(-1200)


def test_a_new_price_does_not_change_earlier_days():
    costs = [Cost("shipping", date(2026, 11, 16), D(10)), Cost("shipping", None, D(8))]
    assert in_force(costs, "shipping", date(2026, 11, 15)).amount == D(8)
    assert in_force(costs, "shipping", date(2026, 11, 16)).amount == D(10)
    days = [Day(date(2026, 11, 15), 10), Day(date(2026, 11, 16), 10)]
    assert _lines(_run(costs, days))["shipping_cost"] == D(-180)


def test_cost_that_starts_inside_the_period_is_partial():
    costs = [Cost("shipping", date(2026, 11, 16), D(8))]
    days = [
        Day(date(2026, 11, 15), 10, D(500), D(50)),
        Day(date(2026, 11, 16), 10, D(500), D(50)),
    ]
    p = _run(costs, days)
    # Neither side of the shipping of Nov 15 is counted.
    assert _lines(p)["shipping_income"] == D(50) and _lines(p)["shipping_cost"] == D(-80)
    assert p["included"]["shipping"] == {"status": "partial", "since": date(2026, 11, 16)}
    assert "shipping only from 2026-11-16" in p["basis"]
    assert not_comparable(p, p)


def test_missing_product_costs_and_average_margin():
    days = [Day(date(2026, 11, 10), 100, D(1000), D(0), D(1000), D(400), D(100), 60)]
    p = _run([], days, net=D(1000), spend=D(0))
    assert p["status"] == "needs_product_costs" and p["estimated_profit"] is None
    p = _run([Cost("average_margin", None, None, D(40))], days, net=D(1000), spend=D(0))
    assert p["status"] == "ok" and p["rough"]
    assert _lines(p)["product_cost"] == D(-460)  # 100 known + 600 x 60%
    assert "rough estimate" in p["basis"]
    # A few products without a cost: the margin fills in, but the figure is not rough.
    days = [Day(date(2026, 11, 10), 100, D(1000), D(0), D(1000), D(950), D(400), 5)]
    p = _run([Cost("average_margin", None, None, D(40))], days, net=D(1000), spend=D(0))
    assert not p["rough"] and _lines(p)["product_cost"] == D(-430)


def test_no_orders_is_a_loss_not_unknown():
    p = _run(ALL_COSTS, [], net=D(0), spend=D(100))
    assert p["status"] == "ok" and p["estimated_profit"] == D(-1300) and p["margin"] is None
    assert p["included"]["shipping"]["status"] == "yes"


def test_ad_spend_in_another_currency_is_named():
    p = _run([], spend=None, ad_spend_known=False)
    assert "ad_spend" not in _lines(p) and "ad spend, shipping" in p["basis"]


def test_periods_with_different_costs_are_not_compared():
    assert not_comparable(_run(ALL_COSTS), _run(ALL_COSTS)) is None
    assert not_comparable(_run(ALL_COSTS), _run([])) == (
        "The two periods don't include the same costs."
    )


@pytest.mark.usefixtures("database")
async def test_costs_api_validation_roles_and_isolation(client):  # noqa: F811
    ws = str(await seed_metrics(client))
    url = f"/api/workspaces/{ws}/costs"
    assert (await client.get(url)).json() == {
        "items": [],
        "store_currencies": [],
        "can_edit": True,
    }
    bad = [
        [{"kind": "shipping"}],
        [{"kind": "shipping", "percent": 5}],
        [{"kind": "average_margin", "percent": 140}],
        [{"kind": "payment_fee"}],
        [{"kind": "fixed_monthly", "amount": -1}],
        [{"kind": "shipping", "amount": 1}, {"kind": "shipping", "amount": 2}],
    ]
    for items in bad:
        r = await client.put(url, json={"currency": "USD", "items": items})
        assert r.status_code == 422, items
    ok = [{"kind": "shipping", "amount": 8}, {"kind": "average_margin", "percent": 40}]
    r = await client.put(url, json={"currency": "USD", "items": ok})
    assert r.status_code == 200, r.text
    # Another currency is kept separately; saving one never removes the other.
    await client.put(url, json={"currency": "GBP", "items": [{"kind": "shipping", "amount": 5}]})
    await client.put(url, json={"currency": "USD", "items": ok[:1]})
    items = (await client.get(url)).json()["items"]
    assert [(i["currency"], i["kind"], float(i["amount"])) for i in items] == [
        ("GBP", "shipping", 5.0),
        ("USD", "shipping", 8.0),
    ]


def test_day_rows_do_not_need_every_day():
    days = [Day(START + timedelta(days=n), 1, D(10), D(1)) for n in (0, 20)]
    p = _run([Cost("payment_fee", None, D(1), D(0))], days, net=D(20), spend=D(0))
    assert _lines(p)["payment_fees"] == D(-2)


@pytest.mark.usefixtures("database")
async def test_outsiders_see_no_costs(client):  # noqa: F811
    import uuid

    ws = str(await seed_metrics(client))
    await client.put(
        f"/api/workspaces/{ws}/costs",
        json={"currency": "USD", "items": [{"kind": "shipping", "amount": 8}]},
    )
    async with tenant_session(await _user_id(client)) as s:
        assert await s.scalar(text("SELECT count(*) FROM business_costs")) >= 1
    async with tenant_session(uuid.uuid4()) as s:
        assert await s.scalar(text("SELECT count(*) FROM business_costs")) == 0
