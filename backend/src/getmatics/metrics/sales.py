"""Store sales from Shopify, and blended figures with ad spend (Google Ads and Meta Ads).

Definitions (shown in the portal's "How it works" and given to ChatGPT):
  orders          orders placed in the period (store's own dates), without cancelled
                  orders, and without test orders unless the store's "include test
                  orders" setting is on
  gross sales     product prices before discounts (order subtotal + discounts)
  discounts       order discounts
  refunds         money refunded in the period (by refund date), including any
                  refunded shipping or tax
  net sales       gross sales - discounts - refunds (no shipping, no tax)
  average order   (gross sales - discounts) / orders
  new customer    the customer's first order in the synced history
  total ROAS      net sales / ad spend, only when both use the same currency
                  (sometimes called MER, marketing efficiency ratio)
  cost per new customer   ad spend / new customers
  product cost    units sold x Shopify "cost per item"; products without a cost are
                  missing, never counted as zero
  estimated profit        net sales - product cost - ad spend, and the costs the owner
                  entered: payment fees, courier cost per order (then the shipping
                  customers paid counts as income) and fixed monthly costs. Costs that
                  were not entered are left out: always say what "profit.basis" says.
                  Null unless at least 90% of product sales have a cost, from Shopify
                  or from the owner's average margin ("rough" when the margin fills in
                  more than 10%)
  profit from orders      estimated profit before the fixed monthly costs

All figures are in the store's currency. Several stores with different currencies are
reported separately, never added up.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.integrations.models import IntegrationStatus
from getmatics.metrics import costs, profit

SOURCE = "Shopify (orders, refunds and product costs as recorded in the store)"
ZERO = Decimal(0)


def _q(value: Decimal | None, places: str = "0.01") -> Decimal | None:
    return None if value is None else value.quantize(Decimal(places), ROUND_HALF_UP)


def _div(a: Decimal | int | None, b: Decimal | int | None) -> Decimal | None:
    if a is None or not b:
        return None
    return Decimal(a) / Decimal(b)


def previous_period(start: date, end: date) -> tuple[date, date]:
    days = (end - start).days + 1
    return start - timedelta(days=days), start - timedelta(days=1)


async def stores(session: AsyncSession, workspace_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = await session.execute(
        text(
            """
            SELECT s.id, s.name, s.shop_domain, s.currency_code, s.time_zone,
                   s.history_done, s.history_from, s.orders_synced_at,
                   s.customers_count, s.include_test_orders,
                   i.status
            FROM shopify_stores s JOIN integrations i ON i.id = s.integration_id
            WHERE s.workspace_id = :ws ORDER BY s.created_at
            """
        ),
        {"ws": workspace_id},
    )
    return [dict(r._mapping) for r in rows]


_ORDERS = """
  FROM shop_orders o
  WHERE o.workspace_id = :ws AND o.store_id = ANY(:stores)
    AND (NOT o.test
         OR o.store_id IN (SELECT id FROM shopify_stores WHERE include_test_orders))
    AND o.cancelled_at IS NULL
"""


async def _totals(
    session: AsyncSession, ws: uuid.UUID, store_ids: list[uuid.UUID], start: date, end: date
) -> dict[str, Any]:
    p = {"ws": ws, "stores": store_ids, "start": start, "end": end}
    o = (
        (
            await session.execute(
                text(
                    f"""
                SELECT count(*) AS orders,
                       coalesce(sum(o.subtotal + o.discounts), 0) AS gross_sales,
                       coalesce(sum(o.discounts), 0) AS discounts,
                       coalesce(sum(o.shipping), 0) AS shipping,
                       coalesce(sum(o.tax), 0) AS tax,
                       count(DISTINCT o.customer_id) AS customers
                {_ORDERS} AND o.order_date BETWEEN :start AND :end
                """
                ),
                p,
            )
        )
        .one()
        ._mapping
    )
    refunds = await session.scalar(
        text(
            """
            SELECT coalesce(sum(f.amount), 0) FROM shop_refunds f
            JOIN shop_orders o ON o.store_id = f.store_id AND o.order_id = f.order_id
            WHERE f.workspace_id = :ws AND f.store_id = ANY(:stores)
              AND (NOT o.test
                   OR o.store_id IN (SELECT id FROM shopify_stores WHERE include_test_orders))
              AND o.cancelled_at IS NULL
              AND f.refund_date BETWEEN :start AND :end
            """
        ),
        p,
    )
    nr = (
        (
            await session.execute(
                text(
                    f"""
                WITH firsts AS (
                  SELECT o.store_id, o.customer_id, min(o.processed_at) AS first_at
                  {_ORDERS} AND o.customer_id IS NOT NULL
                  GROUP BY o.store_id, o.customer_id
                )
                SELECT
                  count(DISTINCT o.customer_id) FILTER (WHERE o.processed_at = f.first_at)
                    AS new_customers,
                  count(DISTINCT o.customer_id) FILTER (WHERE o.processed_at > f.first_at)
                    AS returning_customers,
                  count(*) FILTER (WHERE o.processed_at > f.first_at) AS returning_orders
                FROM shop_orders o
                JOIN firsts f ON f.store_id = o.store_id AND f.customer_id = o.customer_id
                WHERE o.workspace_id = :ws AND o.store_id = ANY(:stores)
                  AND (NOT o.test
                       OR o.store_id IN (SELECT id FROM shopify_stores WHERE include_test_orders))
                  AND o.cancelled_at IS NULL
                  AND o.order_date BETWEEN :start AND :end
                """
                ),
                p,
            )
        )
        .one()
        ._mapping
    )
    lines = (
        (
            await session.execute(
                text(
                    """
                SELECT coalesce(sum(l.quantity), 0) AS units,
                       coalesce(sum(l.net), 0) AS line_net,
                       coalesce(sum(l.net) FILTER (WHERE v.unit_cost IS NOT NULL), 0)
                         AS costed_net,
                       coalesce(sum(l.quantity * v.unit_cost), 0) AS product_cost
                FROM shop_order_lines l
                JOIN shop_orders o ON o.store_id = l.store_id AND o.order_id = l.order_id
                LEFT JOIN shop_variants v
                  ON v.store_id = l.store_id AND v.variant_id = l.variant_id
                WHERE l.workspace_id = :ws AND l.store_id = ANY(:stores)
                  AND (NOT o.test
                       OR o.store_id IN (SELECT id FROM shopify_stores WHERE include_test_orders))
                  AND o.cancelled_at IS NULL
                  AND o.order_date BETWEEN :start AND :end
                """
                ),
                p,
            )
        )
        .one()
        ._mapping
    )
    gross = Decimal(o["gross_sales"])
    discounts = Decimal(o["discounts"])
    refunds = Decimal(refunds or 0)
    net = gross - discounts - refunds
    orders = int(o["orders"])
    coverage = _div(lines["costed_net"], lines["line_net"])
    return {
        "orders": orders,
        "gross_sales": _q(gross),
        "discounts": _q(discounts),
        "refunds": _q(refunds),
        "net_sales": _q(net),
        "shipping": _q(Decimal(o["shipping"])),
        "tax": _q(Decimal(o["tax"])),
        "average_order_value": _q(_div(gross - discounts, orders)),
        "units": int(lines["units"]),
        "customers": int(o["customers"]),
        "new_customers": int(nr["new_customers"] or 0),
        "returning_customers": int(nr["returning_customers"] or 0),
        "returning_order_share": _q(_div(nr["returning_orders"] or 0, orders), "0.0001"),
        "product_cost": _q(Decimal(lines["product_cost"])) if coverage else None,
        "cost_coverage": _q(coverage, "0.0001"),
    }


async def ad_spend(
    session: AsyncSession,
    ws: uuid.UUID,
    start: date,
    end: date,
    platforms: list[str] | None = None,
) -> dict[str, Any]:
    """Ad spend (Google Ads and Meta Ads, or only ``platforms``) of the workspace's
    selected accounts, per currency."""
    rows = await session.execute(
        text(
            """
            SELECT a.currency_code AS currency, sum(d.cost_micros) AS cost_micros
            FROM gads_campaign_daily d
            JOIN ad_accounts a ON a.id = d.ad_account_id
            WHERE d.workspace_id = :ws AND a.workspace_id = :ws AND a.selected
              AND (CAST(:platforms AS text[]) IS NULL OR a.platform = ANY(:platforms))
              AND d.date BETWEEN :start AND :end
            GROUP BY a.currency_code
            """
        ),
        {"ws": ws, "start": start, "end": end, "platforms": platforms},
    )
    by_currency = {r.currency: _q(Decimal(r.cost_micros or 0) / Decimal(1_000_000)) for r in rows}
    return by_currency


def blend(totals: dict[str, Any], spend: Decimal | None, prof: dict[str, Any]) -> dict[str, Any]:
    net = totals["net_sales"]
    return {
        "ad_spend": spend,
        "total_roas": _q(_div(net, spend)) if spend else None,
        "cost_per_new_customer": _q(_div(spend, totals["new_customers"])) if spend else None,
        "ad_spend_share_of_sales": _q(_div(spend, net), "0.0001") if spend and net else None,
        "estimated_profit": prof["estimated_profit"],
        "estimated_margin": prof["margin"],
    }


def _unavailable(status: str, **extra: Any) -> dict[str, Any]:
    return {
        "status": status,
        "rough": False,
        "estimated_profit": None,
        "profit_from_orders": None,
        "margin": None,
        "lines": [],
        "included": {},
        "basis": None,
        **extra,
    }


async def profit_days(
    session: AsyncSession, ws: uuid.UUID, store_ids: list[uuid.UUID], start: date, end: date
) -> list[profit.Day]:
    rows = await session.execute(
        text(
            f"""
            WITH o AS (
              SELECT o.store_id, o.order_id, o.order_date, o.subtotal, o.shipping
              {_ORDERS} AND o.order_date BETWEEN :start AND :end
            ),
            l AS (
              SELECT o.order_date, sum(l.net) AS line_net,
                     sum(l.net) FILTER (WHERE v.unit_cost IS NOT NULL) AS costed_net,
                     sum(l.quantity * v.unit_cost) AS known_cost,
                     sum(l.quantity) FILTER (WHERE v.unit_cost IS NULL) AS uncosted_units
              FROM o
              JOIN shop_order_lines l ON l.store_id = o.store_id AND l.order_id = o.order_id
              LEFT JOIN shop_variants v
                ON v.store_id = l.store_id AND v.variant_id = l.variant_id
              GROUP BY o.order_date
            )
            SELECT o.order_date AS date, count(*) AS orders, sum(o.subtotal) AS products,
                   sum(o.shipping) AS shipping, max(l.line_net) AS line_net,
                   max(l.costed_net) AS costed_net, max(l.known_cost) AS known_cost,
                   max(l.uncosted_units) AS uncosted_units
            FROM o LEFT JOIN l ON l.order_date = o.order_date
            GROUP BY o.order_date ORDER BY o.order_date
            """
        ),
        {"ws": ws, "stores": store_ids, "start": start, "end": end},
    )
    return [
        profit.Day(
            r.date,
            int(r.orders),
            Decimal(r.products or 0),
            Decimal(r.shipping or 0),
            Decimal(r.line_net or 0),
            Decimal(r.costed_net or 0),
            Decimal(r.known_cost or 0),
            int(r.uncosted_units or 0),
        )
        for r in rows
    ]


async def products_without_cost(
    session: AsyncSession,
    ws: uuid.UUID,
    store_ids: list[uuid.UUID],
    start: date,
    end: date,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Best sellers whose sales have no cost per item in Shopify."""
    rows = await session.execute(
        text(
            f"""
            SELECT max(coalesce(p.title, l.title)) AS title, sum(l.net) AS net_sales
            FROM shop_order_lines l
            JOIN (SELECT o.store_id, o.order_id
                  {_ORDERS} AND o.order_date BETWEEN :start AND :end) o
              ON o.store_id = l.store_id AND o.order_id = l.order_id
            LEFT JOIN shop_products p
              ON p.store_id = l.store_id AND p.product_id = l.product_id
            LEFT JOIN shop_variants v
              ON v.store_id = l.store_id AND v.variant_id = l.variant_id
            WHERE v.unit_cost IS NULL
            GROUP BY coalesce(l.product_id::text, l.title)
            ORDER BY net_sales DESC NULLS LAST, title LIMIT :limit
            """
        ),
        {"ws": ws, "stores": store_ids, "start": start, "end": end, "limit": limit},
    )
    return [{"product": r.title, "net_sales": _q(Decimal(r.net_sales or 0))} for r in rows]


async def daily(
    session: AsyncSession,
    ws: uuid.UUID,
    store_ids: list[uuid.UUID],
    start: date,
    end: date,
    platforms: list[str] | None = None,
) -> list[dict[str, Any]]:
    p = {"ws": ws, "stores": store_ids, "start": start, "end": end, "platforms": platforms}
    rows = await session.execute(
        text(
            """
            WITH days AS (SELECT generate_series(:start, :end, interval '1 day')::date AS d),
            o AS (
              SELECT order_date AS d, count(*) AS orders,
                     sum(subtotal + discounts) AS gross, sum(discounts) AS discounts
              FROM shop_orders
              WHERE workspace_id = :ws AND store_id = ANY(:stores) AND (NOT test
                   OR store_id IN (SELECT id FROM shopify_stores WHERE include_test_orders))
                AND cancelled_at IS NULL AND order_date BETWEEN :start AND :end
              GROUP BY order_date
            ),
            f AS (
              SELECT f.refund_date AS d, sum(f.amount) AS refunds
              FROM shop_refunds f
              JOIN shop_orders x ON x.store_id = f.store_id AND x.order_id = f.order_id
              WHERE f.workspace_id = :ws AND f.store_id = ANY(:stores) AND (NOT x.test
                   OR x.store_id IN (SELECT id FROM shopify_stores WHERE include_test_orders))
                AND x.cancelled_at IS NULL AND f.refund_date BETWEEN :start AND :end
              GROUP BY f.refund_date
            ),
            s AS (
              SELECT d.date AS d, sum(d.cost_micros) / 1000000.0 AS spend
              FROM gads_campaign_daily d JOIN ad_accounts a ON a.id = d.ad_account_id
              WHERE d.workspace_id = :ws AND a.workspace_id = :ws AND a.selected
                AND (CAST(:platforms AS text[]) IS NULL OR a.platform = ANY(:platforms))
                AND d.date BETWEEN :start AND :end
              GROUP BY d.date
            )
            SELECT days.d AS date, coalesce(o.orders, 0) AS orders,
                   coalesce(o.gross, 0) - coalesce(o.discounts, 0) - coalesce(f.refunds, 0)
                     AS net_sales,
                   coalesce(f.refunds, 0) AS refunds, coalesce(s.spend, 0) AS ad_spend
            FROM days LEFT JOIN o ON o.d = days.d LEFT JOIN f ON f.d = days.d
            LEFT JOIN s ON s.d = days.d
            ORDER BY days.d
            """
        ),
        p,
    )
    return [
        {
            "date": r.date,
            "orders": int(r.orders),
            "net_sales": _q(Decimal(r.net_sales)),
            "refunds": _q(Decimal(r.refunds)),
            "ad_spend": _q(Decimal(r.ad_spend)),
        }
        for r in rows
    ]


async def top_products(
    session: AsyncSession,
    ws: uuid.UUID,
    store_ids: list[uuid.UUID],
    start: date,
    end: date,
    limit: int = 10,
    sort: str = "net_sales",
) -> list[dict[str, Any]]:
    order = {"net_sales": "net_sales", "units": "units", "profit": "gross_profit"}.get(
        sort, "net_sales"
    )
    rows = await session.execute(
        text(
            f"""
            SELECT coalesce(l.product_id::text, l.title) AS key,
                   max(coalesce(p.title, l.title)) AS title,
                   sum(l.quantity) AS units, sum(l.net) AS net_sales,
                   count(DISTINCT l.order_id) AS orders,
                   bool_and(v.unit_cost IS NOT NULL) AS cost_known,
                   sum(l.quantity * v.unit_cost) AS product_cost,
                   CASE WHEN bool_and(v.unit_cost IS NOT NULL)
                        THEN sum(l.net) - sum(l.quantity * v.unit_cost) END AS gross_profit
            FROM shop_order_lines l
            JOIN shop_orders o ON o.store_id = l.store_id AND o.order_id = l.order_id
            LEFT JOIN shop_products p
              ON p.store_id = l.store_id AND p.product_id = l.product_id
            LEFT JOIN shop_variants v
              ON v.store_id = l.store_id AND v.variant_id = l.variant_id
            WHERE l.workspace_id = :ws AND l.store_id = ANY(:stores)
              AND (NOT o.test
                   OR o.store_id IN (SELECT id FROM shopify_stores WHERE include_test_orders))
              AND o.cancelled_at IS NULL
              AND o.order_date BETWEEN :start AND :end
            GROUP BY 1
            ORDER BY {order} DESC NULLS LAST, title
            LIMIT :limit
            """
        ),
        {"ws": ws, "stores": store_ids, "start": start, "end": end, "limit": limit},
    )
    out = []
    for r in rows:
        net = Decimal(r.net_sales or 0)
        profit = Decimal(r.gross_profit) if r.gross_profit is not None else None
        out.append(
            {
                "product": r.title,
                "units": int(r.units or 0),
                "orders": int(r.orders),
                "net_sales": _q(net),
                "product_cost": _q(Decimal(r.product_cost)) if r.cost_known else None,
                "gross_profit": _q(profit),
                "margin": _q(_div(profit, net), "0.0001") if profit is not None and net else None,
                "cost_known": bool(r.cost_known),
            }
        )
    return out


async def channels(
    session: AsyncSession, ws: uuid.UUID, store_ids: list[uuid.UUID], start: date, end: date
) -> list[dict[str, Any]]:
    """Where orders came from: UTM source/medium when the visit had one, otherwise
    Shopify's referrer source or sales channel."""
    rows = await session.execute(
        text(
            f"""
            SELECT CASE
                     WHEN o.utm_source IS NOT NULL
                       THEN lower(o.utm_source) || coalesce(' / ' || lower(o.utm_medium), '')
                     WHEN o.referrer_source IS NOT NULL THEN lower(o.referrer_source)
                     ELSE coalesce(o.source_name, 'unknown')
                   END AS source,
                   count(*) AS orders, sum(o.subtotal) AS sales
            {_ORDERS} AND o.order_date BETWEEN :start AND :end
            GROUP BY 1 ORDER BY sales DESC NULLS LAST LIMIT 12
            """
        ),
        {"ws": ws, "stores": store_ids, "start": start, "end": end},
    )
    return [
        {"source": r.source, "orders": int(r.orders), "sales": _q(Decimal(r.sales or 0))}
        for r in rows
    ]


async def summary(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    start: date,
    end: date,
    include_daily: bool = True,
    products_limit: int = 10,
    ad_platforms: list[str] | None = None,
    previous: tuple[date, date] | None = None,
) -> dict[str, Any]:
    """Everything the portal's Sales view, Overview and ChatGPT need, in one envelope.
    One entry per currency when stores use different currencies. ``ad_platforms``
    limits the ad spend used in blended figures (default: every ad platform).
    ``previous`` is the period to compare with (default: the days just before)."""
    all_stores = await stores(session, workspace_id)
    prev_start, prev_end = previous or previous_period(start, end)
    result: dict[str, Any] = {
        "period": {"start": start, "end": end},
        "previous_period": {"start": prev_start, "end": prev_end},
        "source": SOURCE,
        "connected": any(s["status"] == IntegrationStatus.CONNECTED.value for s in all_stores),
        "stores": [
            {
                "name": s["name"] or s["shop_domain"],
                "shop_domain": s["shop_domain"],
                "currency": s["currency_code"],
                "status": s["status"],
                "history_complete": s["history_done"],
                "last_synced_at": s["orders_synced_at"],
                "customers_count": s["customers_count"],
            }
            for s in all_stores
        ],
        "currencies": [],
        "warnings": [],
    }
    if not all_stores:
        result["warnings"].append("No Shopify store is connected to this workspace.")
        return result
    if not all(s["history_done"] for s in all_stores):
        result["warnings"].append(
            "The store's order history is still importing; figures may be incomplete."
        )
    spend = await ad_spend(session, workspace_id, start, end, ad_platforms)
    prev_spend = await ad_spend(session, workspace_id, prev_start, prev_end, ad_platforms)
    # Profit has one definition: with some ad platforms left out it is not given at all.
    complete = not ad_platforms or (
        spend == await ad_spend(session, workspace_id, start, end)
        and prev_spend == await ad_spend(session, workspace_id, prev_start, prev_end)
    )
    by_currency: dict[str, list[dict[str, Any]]] = {}
    for s in all_stores:
        by_currency.setdefault(s["currency_code"] or "?", []).append(s)

    async def profit_of(
        group: list[dict[str, Any]],
        entered: list[costs.Cost],
        a: date,
        b: date,
        net: Decimal,
        spent: dict[str, Decimal | None],
    ) -> dict[str, Any]:
        currency = group[0]["currency_code"] or "?"
        if any(not s["history_done"] and s["orders_synced_at"] is None for s in group):
            return _unavailable("importing")
        first = max((s["history_from"] for s in group if s["history_from"]), default=None)
        if first and a < first:
            # Ad spend and fixed costs without the sales of those days: not a real loss.
            return _unavailable("before_store_history", store_history_from=first)
        days = await profit_days(session, workspace_id, [s["id"] for s in group], a, b)
        # In one currency only; other spend is left out and named.
        amount = spent.get(currency) if len(spent) == 1 else None
        return profit.compute(a, b, days, entered, net, amount, not spent or amount is not None)

    for currency, group in by_currency.items():
        ids = [s["id"] for s in group]
        totals = await _totals(session, workspace_id, ids, start, end)
        previous_totals = await _totals(session, workspace_id, ids, prev_start, prev_end)
        same = len(spend) == 1 and currency in spend
        entered = await costs.for_currency(session, workspace_id, currency)
        if complete:
            prof = await profit_of(group, entered, start, end, totals["net_sales"], spend)
            prev_prof = await profit_of(
                group, entered, prev_start, prev_end, previous_totals["net_sales"], prev_spend
            )
        else:
            prof = prev_prof = _unavailable("ad_spend_left_out")
        why_not = profit.not_comparable(prof, prev_prof)
        entry: dict[str, Any] = {
            "currency": currency,
            "totals": totals,
            "previous": previous_totals,
            "blended": blend(totals, spend.get(currency) if same else None, prof),
            # The earlier profit is left out when comparing it would mislead.
            "previous_blended": blend(
                previous_totals,
                prev_spend.get(currency) if len(prev_spend) == 1 else None,
                _unavailable("not_comparable") if why_not else prev_prof,
            ),
            "profit": {
                **prof,
                "previous_estimated_profit": None if why_not else prev_prof["estimated_profit"],
                "previous_profit_from_orders": None if why_not else prev_prof["profit_from_orders"],
                "not_comparable": why_not,
                "products_without_cost": await products_without_cost(
                    session, workspace_id, ids, start, end
                ),
            },
            "top_products": await top_products(
                session, workspace_id, ids, start, end, products_limit
            ),
            "channels": await channels(session, workspace_id, ids, start, end),
        }
        if include_daily:
            entry["daily"] = await daily(session, workspace_id, ids, start, end, ad_platforms)
        if spend and not same:
            result["warnings"].append(
                "Ad spend is in a different currency than the store, so total ROAS "
                "and cost per new customer are not calculated, and profit leaves it out."
            )
        if prof["status"] == "needs_product_costs":
            pct = int((totals["cost_coverage"] or 0) * 100)
            result["warnings"].append(
                f"Only {pct}% of product sales have a cost per item in Shopify, so profit is "
                "not estimated. Add costs in Shopify (Products > variant > Cost per item) or "
                "enter an average margin in Settings > Your costs."
            )
        elif prof["status"] == "before_store_history":
            result["warnings"].append(
                "Profit is not estimated, because this period starts before the store's "
                f"imported history ({prof['store_history_from']})."
            )
        elif prof["status"] == "ad_spend_left_out":
            result["warnings"].append(
                "Profit is not given, because it also depends on ad spend that is not "
                "included in this data."
            )
        result["currencies"].append(entry)
    return result
