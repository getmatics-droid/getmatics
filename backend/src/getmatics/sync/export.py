"""CSV export of synced reports, with names joined in and readable money values.

Runs in the user's tenant session, so Row Level Security limits rows to
workspaces the user can read.
"""

from __future__ import annotations

import csv
import io
import uuid
from collections.abc import Iterator
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.integrations.models import META_ADS_PROVIDER, AdAccount
from getmatics.sync import tables as t
from getmatics.sync.reports import REPORTS, Report

MAX_ROWS = 500_000
MICROS = Decimal(1_000_000)
_SKIP = {"workspace_id", "ad_account_id", "synced_at"}
_METRICS = [
    "impressions",
    "clicks",
    "cost_micros",
    "conversions",
    "conversions_value",
    "all_conversions",
    "all_conversions_value",
]


def _money(micros: Any) -> Decimal | None:
    if micros is None:
        return None
    return (Decimal(micros) / MICROS).quantize(Decimal("0.01"), ROUND_HALF_UP)


def _ratio(num: Any, den: Any, places: str = "0.0001") -> Decimal | None:
    if num is None or not den:
        return None
    return (Decimal(num) / Decimal(den)).quantize(Decimal(places), ROUND_HALF_UP)


def _customer_id(value: int, platform: str | None = None) -> str:
    if platform == META_ADS_PROVIDER:
        return str(value)
    d = f"{value:010d}"
    return f"{d[:3]}-{d[3:6]}-{d[6:]}"


def _build(report: Report):
    f = report.table
    acc = AdAccount.__table__
    columns: list[Any] = []
    joins = f.join(acc, acc.c.id == f.c.ad_account_id)
    if "date" in f.c:
        columns.append(f.c.date)
    if "month" in f.c:
        columns.append(f.c.month)
    columns += [
        acc.c.platform.label("platform"),
        acc.c.customer_id.label("account_id"),
        acc.c.name.label("account_name"),
        acc.c.currency_code.label("currency"),
    ]

    def lookup(entity, keys: list[str], cols: dict[str, Any]) -> None:
        nonlocal joins
        if entity is f or not all(k in f.c for k in keys):
            return
        e = entity.alias()
        cond = [e.c.ad_account_id == f.c.ad_account_id, *(e.c[k] == f.c[k] for k in keys)]
        joins = joins.outerjoin(e, and_(*cond))
        columns.extend(e.c[src].label(label) for label, src in cols.items())

    late: list[Any] = []  # impression share columns go after the metrics
    for name in [c.name for c in f.columns if c.name not in _SKIP and c.name not in _METRICS]:
        if name in ("date", "month"):
            continue
        if "impression_share" in name:
            late.append(f.c[name])
            continue
        columns.append(f.c[name])
        if name == "campaign_id":
            lookup(t.campaigns, ["campaign_id"], {"campaign": "name", "channel": "channel_type"})
        elif name == "ad_group_id":
            lookup(t.ad_groups, ["ad_group_id"], {"ad_group": "name"})
        elif name == "ad_id":
            lookup(t.ads, ["ad_group_id", "ad_id"], {"ad_type": "type", "headlines": "headlines"})
        elif name == "criterion_id":
            lookup(
                t.keywords,
                ["ad_group_id", "criterion_id"],
                {"keyword": "text", "keyword_match_type": "match_type"},
            )
        elif name == "asset_group_id":
            lookup(t.asset_groups, ["asset_group_id"], {"asset_group": "name"})
        elif name == "conversion_action_id":
            lookup(
                t.conversion_actions,
                ["conversion_action_id"],
                {"conversion_action": "name", "conversion_category": "category"},
            )
    columns += [f.c[m] for m in _METRICS if m in f.c]
    columns += late
    return f, select(*columns).select_from(joins)


def _format_row(row: dict[str, Any], is_fact: bool) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in row.items():
        if key == "account_id":
            out[key] = _customer_id(value, row.get("platform"))
        elif key.endswith("_micros"):
            out[key.removesuffix("_micros")] = _money(value)
        elif key in _METRICS and isinstance(value, Decimal):
            out[key] = value.quantize(Decimal("0.01"), ROUND_HALF_UP)
        elif isinstance(value, list):
            out[key] = " | ".join(str(v) for v in value)
        else:
            out[key] = value
    if is_fact and "clicks" in row:  # conversion-action rows carry no clicks or cost
        cost = out.get("cost")
        out["ctr"] = _ratio(row.get("clicks"), row.get("impressions"))
        out["avg_cpc"] = _ratio(cost, row.get("clicks"), "0.01")
        out["conversion_rate"] = _ratio(row.get("conversions"), row.get("clicks"))
        out["cost_per_conversion"] = _ratio(cost, row.get("conversions"), "0.01")
        out["roas"] = _ratio(row.get("conversions_value"), cost, "0.01")
    return out


async def export_rows(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    report_name: str,
    start: date | None,
    end: date | None,
    customer_id: int | None,
) -> list[dict[str, Any]]:
    report = REPORTS[report_name]
    f, stmt = _build(report)
    stmt = stmt.where(f.c.workspace_id == workspace_id)
    if customer_id is not None:
        stmt = stmt.where(AdAccount.__table__.c.customer_id == customer_id)
    date_col = f.c.date if "date" in f.c else (f.c.month if "month" in f.c else None)
    if date_col is not None:
        if start:
            stmt = stmt.where(date_col >= start)
        if end:
            stmt = stmt.where(date_col <= end)
        stmt = stmt.order_by(date_col, AdAccount.__table__.c.customer_id)
    stmt = stmt.limit(MAX_ROWS)
    result = await session.execute(stmt)
    is_fact = report.kind != "entity"
    return [_format_row(dict(r), is_fact) for r in result.mappings()]


# Spreadsheet apps run a cell that starts with one of these as a formula. Search
# terms are typed by the public and ad text by anyone with account access, so such
# text is prefixed with an apostrophe: shown as text, never run.
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(value: Any) -> Any:
    if isinstance(value, str) and value.startswith(_FORMULA_START):
        return "'" + value
    return value


def to_csv(rows: list[dict[str, Any]], empty_header: list[str]) -> Iterator[str]:
    buf = io.StringIO()
    header = list(rows[0].keys()) if rows else empty_header
    writer = csv.DictWriter(buf, fieldnames=header, extrasaction="ignore")
    buf.write("﻿")  # so Excel opens UTF-8 (names in any language) correctly
    writer.writeheader()
    yield buf.getvalue()
    for i in range(0, len(rows), 2000):
        buf.seek(0)
        buf.truncate()
        writer.writerows({k: safe_cell(v) for k, v in row.items()} for row in rows[i : i + 2000])
        yield buf.getvalue()
