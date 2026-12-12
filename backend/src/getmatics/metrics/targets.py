"""Workspace targets (business goals): what insights judge campaigns against and what
the Goals progress compares month-to-date results with.

Without targets, insights compare campaigns with the account's own average and say so.
With targets (in the same currency as the figures), they say whether a campaign meets
the target ROAS or target cost per conversion. ``min_conversions`` is the sample an
insight needs before it draws a firm conclusion.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Table,
    Uuid,
    func,
    select,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.tenancy.models import Base

Objective = Literal["not_set", "sales", "leads", "traffic", "awareness"]
OBJECTIVES: dict[str, str] = {
    "not_set": "Not set",
    "sales": "Online sales (ROAS)",
    "leads": "Leads or calls (cost per lead)",
    "traffic": "Website traffic",
    "awareness": "Awareness",
}
DEFAULT_MIN_CONVERSIONS = 15

# The result a workspace counts as success. "lead" covers lead, call and form actions.
PrimaryOutcome = Literal["purchase", "lead", "call", "form", "signup", "any"]
PRIMARY_OUTCOMES: dict[str, str] = {
    "purchase": "Purchases",
    "lead": "Leads (forms, calls and lead actions)",
    "call": "Calls",
    "form": "Form submissions",
    "signup": "Sign-ups",
    "any": "Any conversion",
}

workspace_targets = Table(
    "workspace_targets",
    Base.metadata,
    Column("workspace_id", Uuid, ForeignKey("workspaces.id"), primary_key=True),
    Column("objective", String(16), nullable=False, server_default="not_set"),
    Column("currency", String(3)),
    Column("target_roas", Numeric(10, 4)),
    Column("target_cpa", Numeric(14, 2)),
    Column("monthly_budget", Numeric(14, 2)),
    Column("min_conversions", Integer, nullable=False, server_default="15"),
    Column("primary_outcome", String(16)),
    Column("target_cpl", Numeric(14, 2)),
    Column("monthly_leads", Integer),
    Column("monthly_conversions", Integer),
    Column("monthly_conversion_value", Numeric(16, 2)),
    Column("monthly_revenue", Numeric(16, 2)),
    Column("growth_pct", Numeric(7, 2)),
    Column("monthly_clicks", Integer),
    Column("target_cpc", Numeric(12, 2)),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_by", Uuid, ForeignKey("users.id")),
)

FIELDS = (
    "objective",
    "currency",
    "target_roas",
    "target_cpa",
    "monthly_budget",
    "min_conversions",
    "primary_outcome",
    "target_cpl",
    "monthly_leads",
    "monthly_conversions",
    "monthly_conversion_value",
    "monthly_revenue",
    "growth_pct",
    "monthly_clicks",
    "target_cpc",
)
# Targets in money: they apply only to figures in the targets' currency.
MONEY_FIELDS = (
    "target_cpa",
    "monthly_budget",
    "target_cpl",
    "monthly_conversion_value",
    "monthly_revenue",
    "target_cpc",
)


def defaults() -> dict[str, Any]:
    return {
        "objective": "not_set",
        "currency": None,
        "target_roas": None,
        "target_cpa": None,
        "monthly_budget": None,
        "min_conversions": DEFAULT_MIN_CONVERSIONS,
        **{
            k: None
            for k in FIELDS
            if k not in ("objective", "currency", "target_roas", "target_cpa", "monthly_budget")
            and k != "min_conversions"
        },
        "updated_at": None,
        "is_set": False,
    }


async def get(session: AsyncSession, workspace_id: uuid.UUID) -> dict[str, Any]:
    row = (
        (
            await session.execute(
                select(workspace_targets).where(workspace_targets.c.workspace_id == workspace_id)
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        return defaults()
    out = {k: row[k] for k in FIELDS}
    out["updated_at"] = row["updated_at"]
    out["is_set"] = True
    return out


async def save(
    session: AsyncSession, workspace_id: uuid.UUID, actor: uuid.UUID, values: dict[str, Any]
) -> dict[str, Any]:
    data = {k: values.get(k) for k in FIELDS}
    if data["min_conversions"] is None:
        data["min_conversions"] = DEFAULT_MIN_CONVERSIONS
    if data["objective"] is None:
        data["objective"] = "not_set"
    stmt = insert(workspace_targets).values(workspace_id=workspace_id, updated_by=actor, **data)
    stmt = stmt.on_conflict_do_update(
        index_elements=[workspace_targets.c.workspace_id],
        set_={**data, "updated_by": actor, "updated_at": func.now()},
    )
    await session.execute(stmt)
    return await get(session, workspace_id)


def for_insights(targets: dict[str, Any] | None, currency: str | None) -> dict[str, Any]:
    """The targets an insight run may use: money targets only in their own currency."""
    t = {**defaults(), **(targets or {})}
    same_currency = bool(t.get("currency")) and t.get("currency") == currency
    as_float = lambda v: float(v) if isinstance(v, Decimal | int | float) else None  # noqa: E731
    return {
        "objective": t["objective"],
        "min_conversions": int(t["min_conversions"] or DEFAULT_MIN_CONVERSIONS),
        "currency": t.get("currency"),
        # ROAS is a ratio, so it applies in any currency.
        "target_roas": as_float(t.get("target_roas")),
        "target_cpa": as_float(t.get("target_cpa")) if same_currency else None,
        "monthly_budget": as_float(t.get("monthly_budget")) if same_currency else None,
        "target_cpl": as_float(t.get("target_cpl")) if same_currency else None,
        "primary_outcome": t.get("primary_outcome"),
        "currency_mismatch": bool(t.get("currency"))
        and not same_currency
        and any(t.get(k) is not None for k in MONEY_FIELDS),
    }
