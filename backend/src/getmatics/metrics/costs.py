"""Costs the owner enters (Settings > Your costs), used by metrics/profit.py.

Every cost is optional. A cost that is not entered is "not included" and is named as
such wherever profit is shown; it is never treated as zero. An entered 0 is a real zero.
Each entry applies from its start date until the next entry of the same kind; an entry
without a start date applies from the beginning. Entries belong to one currency and only
apply to stores in that currency.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import (
    Column,
    Date,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    Table,
    Uuid,
    delete,
    func,
    insert,
    select,
)
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.tenancy.models import Base

Kind = Literal["payment_fee", "shipping", "fixed_monthly", "average_margin"]

business_costs = Table(
    "business_costs",
    Base.metadata,
    Column("id", Uuid, primary_key=True, server_default=func.gen_random_uuid()),
    Column("workspace_id", Uuid, ForeignKey("workspaces.id"), nullable=False),
    Column("currency", String(3), nullable=False),
    Column("kind", String(16), nullable=False),
    Column("start_date", Date),
    Column("amount", Numeric(14, 2)),
    Column("percent", Numeric(6, 3)),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_by", Uuid, ForeignKey("users.id")),
)


@dataclass(frozen=True)
class Cost:
    kind: Kind
    start_date: date | None = None
    amount: Decimal | None = None
    percent: Decimal | None = None


def in_force(costs: Iterable[Cost], kind: Kind, day: date) -> Cost | None:
    """The entry of this kind that applies on ``day``, if any."""
    found = [c for c in costs if c.kind == kind and (c.start_date or date.min) <= day]
    return max(found, key=lambda c: c.start_date or date.min, default=None)


async def for_currency(session: AsyncSession, workspace_id: uuid.UUID, currency: str) -> list[Cost]:
    return [
        Cost(r["kind"], r["start_date"], r["amount"], r["percent"])
        for r in await entries(session, workspace_id)
        if r["currency"] == currency
    ]


async def entries(session: AsyncSession, workspace_id: uuid.UUID) -> list[dict[str, Any]]:
    c = business_costs.c
    rows = await session.execute(
        select(c.currency, c.kind, c.start_date, c.amount, c.percent)
        .where(c.workspace_id == workspace_id)
        .order_by(c.currency, c.kind, c.start_date.nulls_first())
    )
    return [dict(r) for r in rows.mappings()]


async def replace(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    actor: uuid.UUID,
    currency: str,
    items: list[Cost],
) -> None:
    """Replace every cost of one currency."""
    c = business_costs.c
    await session.execute(
        delete(business_costs).where(c.workspace_id == workspace_id, c.currency == currency)
    )
    if items:
        await session.execute(
            insert(business_costs),
            [
                {
                    "workspace_id": workspace_id,
                    "currency": currency,
                    "kind": i.kind,
                    "start_date": i.start_date,
                    "amount": i.amount,
                    "percent": i.percent,
                    "updated_by": actor,
                }
                for i in items
            ],
        )
