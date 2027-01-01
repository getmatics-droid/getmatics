"""Shopify sync: every store moves through Shopify bulk exports, one at a time.

Each call to ``sync_store`` does at most one small step, so the sync loop can visit
every store every 30 seconds:

  1. A bulk export is running: ask Shopify how it is going. When it is done,
     download the file (JSON lines) and write it to the database.
  2. Nothing running: start the next export that is due, in this order:
       history   orders created since the start of the chosen history (once, and
                 again when the history is made longer)
       products  products and variants with their cost per item (daily)
       orders    orders changed since the last refresh (every 30 minutes),
                 which also brings in refunds, cancellations and edits

Bulk exports do not count against Shopify's request rate limits, and one code path
handles a 10-order store and a 100,000-order store alike.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import delete, select, text, update
from sqlalchemy.dialects.postgresql import insert

from getmatics.billing import plans
from getmatics.config import get_settings
from getmatics.db import system_session
from getmatics.integrations import crypto
from getmatics.integrations.models import Integration, IntegrationCredential, IntegrationStatus
from getmatics.integrations.shopify import models as m
from getmatics.integrations.shopify.gateway import (
    ReconnectNeeded,
    ShopifyError,
    ShopifyGateway,
    Token,
    app_by_client_id,
)
from getmatics.sync.dates import add_months
from getmatics.tenancy.models import Workspace

log = logging.getLogger(__name__)

PRODUCTS_EVERY = timedelta(hours=24)
# Orders changed a little before the last export started are fetched again: Shopify
# can stamp an update a moment before it becomes visible to exports.
CURSOR_OVERLAP = timedelta(minutes=10)
# An export that has not finished after this long is abandoned and started again.
BULK_TIMEOUT = timedelta(hours=6)

_MONEY = "{ shopMoney { amount } }"

ORDER_FIELDS = f"""
  id name createdAt processedAt updatedAt cancelledAt test
  displayFinancialStatus sourceName
  subtotalPriceSet {_MONEY}
  totalDiscountsSet {_MONEY}
  totalShippingPriceSet {_MONEY}
  totalTaxSet {_MONEY}
  totalPriceSet {_MONEY}
  totalRefundedSet {_MONEY}
  customer {{ id }}
  customerJourneySummary {{
    lastVisit {{ source utmParameters {{ source medium campaign }} }}
  }}
  refunds {{ id createdAt totalRefundedSet {_MONEY} }}
  lineItems {{ edges {{ node {{
    id name sku quantity
    product {{ id }}
    variant {{ id }}
    originalTotalSet {_MONEY}
    discountedTotalSet {_MONEY}
  }} }} }}
"""

PRODUCTS_QUERY = """
{ products { edges { node {
  id title status vendor productType
  variants { edges { node {
    id title sku price
    inventoryItem { unitCost { amount } }
  } } }
} } } }
"""


def orders_query(search: str) -> str:
    return f'{{ orders(query: "{search}") {{ edges {{ node {{ {ORDER_FIELDS} }} }} }} }}'


def gid(value: Any) -> int | None:
    """'gid://shopify/Order/123' -> 123."""
    if not isinstance(value, str) or "/" not in value:
        return None
    tail = value.rsplit("/", 1)[1].split("?")[0]
    return int(tail) if tail.isdigit() else None


def _kind(value: Any) -> str | None:
    return value.split("/")[3] if isinstance(value, str) and value.count("/") >= 4 else None


def _amount(obj: Any) -> Decimal:
    try:
        return Decimal(str(((obj or {}).get("shopMoney") or {}).get("amount") or "0"))
    except ArithmeticError:
        return Decimal(0)


def _ts(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def zone(time_zone: str | None):
    try:
        return ZoneInfo(time_zone) if time_zone else UTC
    except (ZoneInfoNotFoundError, ValueError):
        return UTC


@dataclass
class OrderBatch:
    orders: list[dict[str, Any]]
    lines: list[dict[str, Any]]
    refunds: list[dict[str, Any]]


def parse_orders(rows: list[dict[str, Any]], time_zone: str | None) -> OrderBatch:
    """Bulk export lines -> table rows. Line items come as their own lines with
    ``__parentId`` pointing at the order; refunds are inside the order."""
    tz = zone(time_zone)
    batch = OrderBatch([], [], [])
    for r in rows:
        kind = _kind(r.get("id"))
        if kind == "Order" and "__parentId" not in r:
            processed = _ts(r.get("processedAt")) or _ts(r.get("createdAt"))
            visit = (r.get("customerJourneySummary") or {}).get("lastVisit") or {}
            utm = visit.get("utmParameters") or {}
            order_id = gid(r["id"])
            batch.orders.append(
                {
                    "order_id": order_id,
                    "name": r.get("name"),
                    "created_at": _ts(r.get("createdAt")),
                    "processed_at": processed,
                    "updated_at": _ts(r.get("updatedAt")) or processed,
                    "cancelled_at": _ts(r.get("cancelledAt")),
                    "order_date": processed.astimezone(tz).date(),
                    "test": bool(r.get("test")),
                    "financial_status": r.get("displayFinancialStatus"),
                    "source_name": r.get("sourceName"),
                    # None when Shopify sends no subtotal: filled in from the line items.
                    "subtotal": (
                        _amount(r["subtotalPriceSet"]) if r.get("subtotalPriceSet") else None
                    ),
                    "discounts": _amount(r.get("totalDiscountsSet")),
                    "shipping": _amount(r.get("totalShippingPriceSet")),
                    "tax": _amount(r.get("totalTaxSet")),
                    "total": _amount(r.get("totalPriceSet")),
                    "refunded": _amount(r.get("totalRefundedSet")),
                    "customer_id": gid((r.get("customer") or {}).get("id")),
                    "country_code": None,
                    "region_code": None,
                    "utm_source": utm.get("source"),
                    "utm_medium": utm.get("medium"),
                    "utm_campaign": utm.get("campaign"),
                    "referrer_source": visit.get("source"),
                }
            )
            for f in r.get("refunds") or []:
                created = _ts(f.get("createdAt")) or processed
                batch.refunds.append(
                    {
                        "refund_id": gid(f.get("id")),
                        "order_id": order_id,
                        "created_at": created,
                        "refund_date": created.astimezone(tz).date(),
                        "amount": _amount(f.get("totalRefundedSet")),
                    }
                )
        elif kind == "LineItem":
            batch.lines.append(
                {
                    "line_id": gid(r["id"]),
                    "order_id": gid(r.get("__parentId")),
                    "product_id": gid((r.get("product") or {}).get("id")),
                    "variant_id": gid((r.get("variant") or {}).get("id")),
                    "title": r.get("name"),
                    "sku": r.get("sku") or None,
                    "quantity": int(r.get("quantity") or 0),
                    "gross": _amount(r.get("originalTotalSet")),
                    "net": _amount(r.get("discountedTotalSet")),
                }
            )
    batch.refunds = [f for f in batch.refunds if f["refund_id"] is not None]
    by_order: dict[int | None, Decimal] = {}
    for line in batch.lines:
        by_order[line["order_id"]] = by_order.get(line["order_id"], Decimal(0)) + line["net"]
    for o in batch.orders:
        if o["subtotal"] is None:
            o["subtotal"] = by_order.get(o["order_id"], Decimal(0))
    return batch


def parse_products(rows: list[dict[str, Any]]) -> tuple[list[dict], list[dict]]:
    products, variants = [], []
    for r in rows:
        kind = _kind(r.get("id"))
        if kind == "Product":
            products.append(
                {
                    "product_id": gid(r["id"]),
                    "title": r.get("title"),
                    "status": r.get("status"),
                    "vendor": r.get("vendor"),
                    "product_type": r.get("productType"),
                }
            )
        elif kind == "ProductVariant":
            cost = ((r.get("inventoryItem") or {}).get("unitCost") or {}).get("amount")
            variants.append(
                {
                    "variant_id": gid(r["id"]),
                    "product_id": gid(r.get("__parentId")),
                    "title": r.get("title"),
                    "sku": r.get("sku") or None,
                    "price": Decimal(str(r["price"])) if r.get("price") is not None else None,
                    # Missing cost stays missing (NULL), never zero.
                    "unit_cost": Decimal(str(cost)) if cost is not None else None,
                }
            )
    return products, variants


async def _upsert(s, table, rows: list[dict], keys: list[str]) -> None:
    for i in range(0, len(rows), 1000):
        chunk = rows[i : i + 1000]
        stmt = insert(table).values(chunk)
        cols = {c: stmt.excluded[c] for c in chunk[0] if c not in keys}
        await s.execute(stmt.on_conflict_do_update(index_elements=keys, set_=cols))


async def write_orders(store: m.ShopifyStore, batch: OrderBatch) -> int:
    owner = {"workspace_id": store.workspace_id, "store_id": store.id}
    async with system_session() as s:
        if not batch.orders:
            return 0
        ids = [o["order_id"] for o in batch.orders]
        await _upsert(s, m.orders, [{**owner, **o} for o in batch.orders], ["store_id", "order_id"])
        # An edited order can lose line items or refunds: replace them as a whole.
        for table in (m.order_lines, m.refunds):
            for i in range(0, len(ids), 5000):
                await s.execute(
                    delete(table).where(
                        table.c.store_id == store.id, table.c.order_id.in_(ids[i : i + 5000])
                    )
                )
        known = set(ids)
        lines = [{**owner, **x} for x in batch.lines if x["order_id"] in known]
        if lines:
            await _upsert(s, m.order_lines, lines, ["store_id", "line_id"])
        if batch.refunds:
            await _upsert(
                s, m.refunds, [{**owner, **x} for x in batch.refunds], ["store_id", "refund_id"]
            )
    return len(batch.orders)


async def write_products(store: m.ShopifyStore, products: list[dict], variants: list[dict]) -> int:
    owner = {"workspace_id": store.workspace_id, "store_id": store.id}
    now = datetime.now(UTC)
    async with system_session() as s:
        if products:
            await _upsert(
                s,
                m.products,
                [{**owner, **p, "synced_at": now} for p in products],
                ["store_id", "product_id"],
            )
        if variants:
            await _upsert(
                s,
                m.variants,
                [{**owner, **v, "synced_at": now} for v in variants],
                ["store_id", "variant_id"],
            )
        # Deleted in Shopify: not in this full export any more.
        for table in (m.products, m.variants):
            await s.execute(
                delete(table).where(table.c.store_id == store.id, table.c.synced_at < now)
            )
    return len(products)


def history_start(store: m.ShopifyStore, now: datetime) -> date:
    today = now.astimezone(zone(store.time_zone)).date()
    return add_months(today, -store.history_months)


def next_export(store: m.ShopifyStore, now: datetime) -> tuple[str, str] | None:
    """(kind, query) of the export that is due, or None."""
    every = timedelta(minutes=get_settings().shopify_order_refresh_minutes)
    if not store.history_done:
        start = store.history_from or history_start(store, now)
        return "history", orders_query(f"created_at:>='{start.isoformat()}'")
    if store.products_synced_at is None or now - store.products_synced_at >= PRODUCTS_EVERY:
        return "products", PRODUCTS_QUERY
    if store.orders_synced_at is None or now - store.orders_synced_at >= every:
        since = (store.orders_cursor or now - timedelta(days=1)) - CURSOR_OVERLAP
        return "orders", orders_query(f"updated_at:>='{since.astimezone(UTC).isoformat()}'")
    return None


async def _load(store_id: uuid.UUID):
    async with system_session() as s:
        return (
            await s.execute(
                select(m.ShopifyStore, Integration, IntegrationCredential)
                .join(Integration, Integration.id == m.ShopifyStore.integration_id)
                .outerjoin(
                    IntegrationCredential, IntegrationCredential.integration_id == Integration.id
                )
                .where(m.ShopifyStore.id == store_id)
            )
        ).first()


async def _save_store(store_id: uuid.UUID, **values: Any) -> None:
    async with system_session() as s:
        await s.execute(
            update(m.ShopifyStore).where(m.ShopifyStore.id == store_id).values(**values)
        )


async def mark_reconnect(integration_id: uuid.UUID, message: str) -> None:
    async with system_session() as s:
        await s.execute(
            update(Integration)
            .where(Integration.id == integration_id)
            .values(status=IntegrationStatus.NEEDS_RECONNECT, last_error=message)
        )


async def access_token(
    gateway: ShopifyGateway, store: m.ShopifyStore, credential: IntegrationCredential
) -> str:
    """The store's access token, refreshed (and saved) when it is about to expire."""
    token = Token.from_json(crypto.decrypt(credential.refresh_token_encrypted))
    if not token.needs_refresh():
        return token.access_token
    keys = app_by_client_id(get_settings(), store.client_id)
    async with system_session() as s:
        # The app and the sync process both come here, and a refresh token works once:
        # wait for the other one and use what it saved.
        await s.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
            {"k": f"shopify-token:{store.id}"},
        )
        row = await s.get(IntegrationCredential, store.integration_id)
        if row is None:
            raise ReconnectNeeded("The store was disconnected. Connect it again.")
        token = Token.from_json(crypto.decrypt(row.refresh_token_encrypted))
        if not token.needs_refresh():
            return token.access_token
        if keys is None or not token.refresh_token:
            raise ReconnectNeeded(
                "The Shopify app this store connected through is no longer configured on the "
                "server. Connect the store again."
            )
        fresh = await gateway.refresh(store.shop_domain, keys, token.refresh_token)
        row.refresh_token_encrypted = crypto.encrypt(fresh.to_json())
    return fresh.access_token


async def sync_store(
    gateway: ShopifyGateway, store_id: uuid.UUID, now: datetime | None = None
) -> str:
    """One step for one store. Returns what happened (for logs and tests)."""
    now = now or datetime.now(UTC)
    loaded = await _load(store_id)
    if loaded is None:
        return "missing"
    store, integration, credential = loaded
    if integration.status != IntegrationStatus.CONNECTED or credential is None:
        return "not_connected"
    try:
        token = await access_token(gateway, store, credential)
        if store.bulk_operation_id:
            return await _check_export(gateway, store, token, now)
        due = next_export(store, now)
        if due is None:
            return "idle"
        kind, query = due
        if kind != "orders" or store.name is None:
            info = await gateway.shop_info(store.shop_domain, token)
            await _save_store(
                store.id,
                name=info.name or store.name,
                currency_code=info.currency_code or store.currency_code,
                time_zone=info.time_zone or store.time_zone,
                customers_count=info.customers_count,
            )
        op_id = await gateway.start_bulk(store.shop_domain, token, query)
        values: dict[str, Any] = {
            "bulk_operation_id": op_id,
            "bulk_kind": kind,
            "bulk_started_at": now,
            "bulk_cursor": now,
        }
        if kind == "history" and store.history_from is None:
            values["history_from"] = history_start(store, now)
        await _save_store(store.id, **values)
        return f"started:{kind}"
    except ReconnectNeeded as exc:
        await mark_reconnect(integration.id, str(exc))
        await _save_store(store.id, bulk_operation_id=None, bulk_kind=None, last_error=str(exc))
        return "reconnect"
    except ShopifyError as exc:
        await _save_store(store.id, last_error=str(exc))
        return "error"


async def _check_export(
    gateway: ShopifyGateway, store: m.ShopifyStore, token: str, now: datetime
) -> str:
    status = await gateway.bulk_status(store.shop_domain, token, store.bulk_operation_id)
    started = store.bulk_started_at or now
    if status.status in ("CREATED", "RUNNING", "CANCELING"):
        if now - started > BULK_TIMEOUT:
            await _save_store(
                store.id,
                bulk_operation_id=None,
                bulk_kind=None,
                last_error="A Shopify export took too long; starting it again.",
            )
            return "timeout"
        return "waiting"
    clear = {"bulk_operation_id": None, "bulk_kind": None, "bulk_started_at": None}
    if status.status != "COMPLETED":
        why = (status.error_code or status.status).lower()
        await _save_store(
            store.id,
            **clear,
            last_error=f"Shopify's export stopped ({why}); it will be tried again.",
        )
        return "failed"
    rows = await gateway.download(status.url) if status.url else []
    kind = store.bulk_kind
    if kind == "products":
        products, variants = parse_products(rows)
        n = await write_products(store, products, variants)
        await _save_store(store.id, **clear, products_synced_at=now, last_error=None)
    else:
        n = await write_orders(store, parse_orders(rows, store.time_zone))
        values = {**clear, "orders_cursor": store.bulk_cursor, "orders_synced_at": now}
        if kind == "history":
            values["history_done"] = True
        await _save_store(store.id, **values, last_error=None)
    log.info("shopify export imported", extra={"kind": kind, "rows": n})
    return f"imported:{kind}:{n}"


async def active_store_ids() -> list[uuid.UUID]:
    async with system_session() as s:
        rows = await s.scalars(
            select(m.ShopifyStore)
            .join(Integration, Integration.id == m.ShopifyStore.integration_id)
            .join(Workspace, Workspace.id == m.ShopifyStore.workspace_id)
            .where(
                Integration.status == IntegrationStatus.CONNECTED,
                Workspace.archived_at.is_(None),
            )
        )
        return [x.id for x in await plans.unlocked(s, list(rows))]


async def run_all(gateway: ShopifyGateway) -> dict[str, str]:
    """One step for every connected store."""
    results = {}
    for store_id in await active_store_ids():
        try:
            results[str(store_id)] = await sync_store(gateway, store_id)
        except Exception:  # noqa: BLE001 - one store's failure must not stop the others
            log.exception("shopify sync step failed", extra={"store_id": str(store_id)})
            results[str(store_id)] = "crashed"
            continue
        if results[str(store_id)] not in ("idle", "waiting"):
            log.info(
                "shopify sync step",
                extra={"store_id": str(store_id), "result": results[str(store_id)]},
            )
    return results
