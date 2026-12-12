"""Check imported Google Ads data against Google Ads itself.

For each selected account, period and daily report, this runs the report's own
query live against the Google Ads API, totals it per row key (campaign, keyword,
device, ...) over the period, and compares those totals with what the database
holds for the same period. It also compares the account total from Google's
``customer`` resource with the sum of the imported campaign rows, which catches
campaigns missing from the import.

python -m getmatics.reconcile --preset last_7_days --preset last_month
python -m getmatics.reconcile --start 2026-11-01 --end 2026-11-30 --out diff.csv
    [--workspace <uuid>] [--account 123-456-7890] [--report campaign_daily ...]

Impressions, clicks and cost must match exactly. Conversions and conversion value
can differ for recent days because Google keeps adding late conversions after our
last import; those differences are labelled, not hidden. Every API request is
counted against the daily operation limit like the sync worker's.

Read-only towards Google. It reads the database with a system session, so it is
an operator tool: never expose it to users.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import sys
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, func, select

from getmatics.config import get_settings
from getmatics.db import get_engine, system_session
from getmatics.integrations import crypto
from getmatics.integrations.google_ads.gateway import GoogleAdsGateway, GoogleAdsRest
from getmatics.integrations.models import (
    AdAccount,
    Integration,
    IntegrationCredential,
    IntegrationStatus,
)
from getmatics.metrics.service import format_customer_id
from getmatics.sync import dates, planner
from getmatics.sync import tables as t
from getmatics.sync.export import safe_cell
from getmatics.sync.reports import DAILY_REPORTS, REPORTS, Report, _metrics, g
from getmatics.sync.worker import PROVIDER, _merge
from getmatics.tenancy.models import Workspace

EXACT = ("impressions", "clicks", "cost_micros")
CONVERSION = ("conversions", "conversions_value", "all_conversions", "all_conversions_value")
# Conversion figures are stored with 6 decimals; Google sends doubles.
TOLERANCE = Decimal("0.000001")
LATE_CONVERSION_DAYS = 90  # the longest click-through window Google allows

ACCOUNT_TOTAL_QUERY = """SELECT segments.date, metrics.impressions, metrics.clicks,
  metrics.cost_micros, metrics.conversions, metrics.conversions_value,
  metrics.all_conversions, metrics.all_conversions_value
FROM customer
WHERE segments.date BETWEEN '{start}' AND '{end}'"""


@dataclass(frozen=True)
class Period:
    label: str
    start: date
    end: date


@dataclass
class Difference:
    account: str
    period: str
    report: str
    key: str
    metric: str
    database: Decimal | None
    google: Decimal | None
    note: str

    def row(self) -> dict[str, Any]:
        diff = None
        if self.database is not None and self.google is not None:
            diff = self.database - self.google
        return {
            "account": self.account,
            "period": self.period,
            "report": self.report,
            "key": self.key,
            "metric": self.metric,
            "database": self.database,
            "google": self.google,
            "difference": diff,
            "note": self.note,
        }


@dataclass
class Summary:
    account: str
    period: str
    report: str
    keys: int = 0
    matched: int = 0
    exact_mismatches: int = 0
    conversion_mismatches: int = 0
    coverage_note: str = ""


@dataclass
class Result:
    summaries: list[Summary] = field(default_factory=list)
    differences: list[Difference] = field(default_factory=list)
    operations: int = 0
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(s.exact_mismatches == 0 for s in self.summaries)


# --- pure comparison --------------------------------------------------------------


def key_columns(report: Report) -> list[str]:
    """The columns that identify one row of the report once dates are summed away."""
    skip = {"ad_account_id", "date", "month", *report.scope}
    return [c.name for c in report.table.primary_key.columns if c.name not in skip]


def metric_columns(report: Report) -> list[str]:
    return [c for c in (*EXACT, *CONVERSION) if c in report.table.c]


def total_by_key(
    rows: Iterable[dict[str, Any]], keys: list[str], metrics: list[str]
) -> dict[tuple, dict[str, Decimal]]:
    out: dict[tuple, dict[str, Decimal]] = {}
    for r in rows:
        k = tuple(r.get(c) for c in keys)
        acc = out.setdefault(k, dict.fromkeys(metrics, Decimal(0)))
        for m in metrics:
            acc[m] += Decimal(str(r.get(m) or 0))
    return out


def compare(
    database: dict[tuple, dict[str, Decimal]],
    google: dict[tuple, dict[str, Decimal]],
    keys: list[str],
    metrics: list[str],
    *,
    account: str,
    period: Period,
    report: str,
    late_possible: bool,
    last_synced_at: datetime | None,
) -> tuple[Summary, list[Difference]]:
    """Compare per-key totals. A key present on one side only is compared with
    zero on the other: Google leaves out rows with no activity."""
    summary = Summary(account=account, period=period.label, report=report)
    diffs: list[Difference] = []
    synced = f"{last_synced_at:%Y-%m-%d %H:%M} UTC" if last_synced_at else "never"
    for k in sorted(set(database) | set(google), key=lambda x: tuple(str(v) for v in x)):
        summary.keys += 1
        db = database.get(k)
        live = google.get(k)
        label = ", ".join(f"{c}={v}" for c, v in zip(keys, k, strict=True)) or "account"
        row_ok = True
        for m in metrics:
            a = db[m] if db else Decimal(0)
            b = live[m] if live else Decimal(0)
            if abs(a - b) <= (0 if m in EXACT else TOLERANCE):
                continue
            row_ok = False
            if m in EXACT:
                summary.exact_mismatches += 1
                note = (
                    "missing in database"
                    if db is None
                    else ("not in Google's answer" if live is None else "mismatch")
                )
            else:
                summary.conversion_mismatches += 1
                note = (
                    f"possibly late conversions recorded after the last import ({synced})"
                    if late_possible
                    else "conversion mismatch outside the late-conversion window"
                )
            diffs.append(Difference(account, period.label, report, label, m, a, b, note))
        if row_ok:
            summary.matched += 1
    return summary, diffs


def preset(name: str, today: date) -> Period:
    """Named periods ending yesterday (today is never complete)."""
    yesterday = today - timedelta(days=1)
    if name == "last_7_days":
        return Period(name, yesterday - timedelta(days=6), yesterday)
    if name == "last_30_days":
        return Period(name, yesterday - timedelta(days=29), yesterday)
    if name == "last_month":
        end = today.replace(day=1) - timedelta(days=1)
        return Period(name, end.replace(day=1), end)
    if name == "last_6_months":
        end = today.replace(day=1) - timedelta(days=1)
        return Period(name, dates.add_months(end.replace(day=1), -5), end)
    raise ValueError(f"Unknown preset: {name}")


PRESETS = ["last_7_days", "last_30_days", "last_month", "last_6_months"]


# --- database side ----------------------------------------------------------------


async def database_totals(
    account_id: uuid.UUID, report: Report, period: Period
) -> dict[tuple, dict[str, Decimal]]:
    table = report.table
    keys = key_columns(report)
    metrics = metric_columns(report)
    stmt = (
        select(
            *(table.c[k] for k in keys),
            *(func.coalesce(func.sum(table.c[m]), 0).label(m) for m in metrics),
        )
        .where(
            and_(
                table.c.ad_account_id == account_id,
                table.c.date.between(period.start, period.end),
                *(table.c[k] == v for k, v in report.scope.items()),
            )
        )
        .group_by(*(table.c[k] for k in keys))
    )
    async with system_session() as s:
        rows = (await s.execute(stmt)).mappings().all()
    return total_by_key(rows, keys, metrics)


async def coverage(account_id: uuid.UUID) -> dict[str, Any]:
    async with system_session() as s:
        rows = (
            await s.execute(
                select(t.data_coverage).where(t.data_coverage.c.ad_account_id == account_id)
            )
        ).mappings()
        return {r["report"]: r for r in rows}


async def _count_operations(n: int) -> None:
    from sqlalchemy.dialects.postgresql import insert

    if n <= 0:
        return
    async with system_session() as s:
        await s.execute(
            insert(t.api_usage)
            .values(day=datetime.now(UTC).date(), provider=PROVIDER, operations=n)
            .on_conflict_do_update(
                index_elements=["day", "provider"],
                set_={"operations": t.api_usage.c.operations + n},
            )
        )


async def _accounts(workspace_id: uuid.UUID | None, customer_id: int | None):
    stmt = (
        select(AdAccount, Integration, IntegrationCredential, Workspace.name)
        .join(Workspace, Workspace.id == AdAccount.workspace_id)
        .join(Integration, Integration.id == AdAccount.integration_id)
        .join(IntegrationCredential, IntegrationCredential.integration_id == Integration.id)
        .where(
            AdAccount.selected.is_(True),
            AdAccount.accessible.is_(True),
            Integration.status == IntegrationStatus.CONNECTED,
        )
        .order_by(AdAccount.workspace_id, AdAccount.customer_id)
    )
    if workspace_id is not None:
        stmt = stmt.where(AdAccount.workspace_id == workspace_id)
    if customer_id is not None:
        stmt = stmt.where(AdAccount.customer_id == customer_id)
    async with system_session() as s:
        return (await s.execute(stmt)).all()


# --- run --------------------------------------------------------------------------


async def run(
    gateway: GoogleAdsGateway,
    periods: list[Period] | None,
    presets: list[str] | None = None,
    reports: list[Report] | None = None,
    workspace_id: uuid.UUID | None = None,
    customer_id: int | None = None,
    now: datetime | None = None,
) -> Result:
    now = now or datetime.now(UTC)
    result = Result()
    reports = reports or DAILY_REPORTS
    tokens: dict[uuid.UUID, str] = {}
    rows = await _accounts(workspace_id, customer_id)
    seen: dict[int, list[str]] = {}
    for account, _, _, ws_name in rows:
        seen.setdefault(account.customer_id, []).append(ws_name)
    for cid, names in seen.items():
        if len(names) > 1:
            result.warnings.append(
                f"Account {format_customer_id(cid)} is selected in {len(names)} workspaces "
                f"({', '.join(names)}): it is imported and checked once per workspace."
            )
    for account, integration, credential, ws_name in rows:
        label = f"{format_customer_id(account.customer_id)} ({ws_name})"
        today = dates.account_today(account.time_zone, now)
        account_periods = list(periods or []) + [preset(p, today) for p in presets or []]
        cov = await coverage(account.id)
        async with system_session() as s:
            channels = await planner.account_channels(s, account.id)
        applicable = [r for r in reports if r.applies_to(channels)]
        if integration.id not in tokens:
            tokens[integration.id] = await gateway.access_token(
                crypto.decrypt(credential.refresh_token_encrypted)
            )
        token = tokens[integration.id]

        async def search(
            query: str, token: str = token, account: AdAccount = account
        ) -> list[dict[str, Any]]:
            before = getattr(gateway, "request_count", None)
            try:
                return await gateway.search(
                    token, account.customer_id, account.login_customer_id, query
                )
            finally:
                after = getattr(gateway, "request_count", None)
                n = after - before if before is not None else 1
                result.operations += n
                await _count_operations(n)

        for period in account_periods:
            late = period.end >= today - timedelta(days=LATE_CONVERSION_DAYS)
            # Account total from Google vs the sum of imported campaign rows.
            live = await search(ACCOUNT_TOTAL_QUERY.format(start=period.start, end=period.end))
            camp = REPORTS["campaign_daily"]
            metrics = metric_columns(camp)
            live_total = total_by_key(
                (_metrics(r) for r in live if g(r, "segments.date")), [], metrics
            )
            db_total = total_by_key(
                (v for v in (await database_totals(account.id, camp, period)).values()),
                [],
                metrics,
            )
            c = cov.get("campaign_daily")
            summary, diffs = compare(
                db_total,
                live_total,
                [],
                metrics,
                account=label,
                period=period,
                report="account_total",
                late_possible=late,
                last_synced_at=c["last_synced_at"] if c else None,
            )
            result.summaries.append(summary)
            result.differences.extend(diffs)

            for report in applicable:
                c = cov.get(report.name)
                note = ""
                if c is None:
                    note = "not imported"
                elif c["first_date"] > period.start or c["last_date"] < period.end:
                    note = f"imported {c['first_date']} to {c['last_date']} only"
                raw = await search(report.gaql(period.start, period.end))
                rows = _merge(report, [m for m in map(report.map_row, raw) if m is not None])
                keys, metrics = key_columns(report), metric_columns(report)
                summary, diffs = compare(
                    await database_totals(account.id, report, period),
                    total_by_key(rows, keys, metrics),
                    keys,
                    metrics,
                    account=label,
                    period=period,
                    report=report.name,
                    late_possible=late,
                    last_synced_at=c["last_synced_at"] if c else None,
                )
                summary.coverage_note = note
                result.summaries.append(summary)
                result.differences.extend(diffs)
    return result


def write_csv(result: Result, path: str) -> None:
    fields = [
        "account",
        "period",
        "report",
        "key",
        "metric",
        "database",
        "google",
        "difference",
        "note",
    ]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for d in result.differences:
            w.writerow({k: safe_cell(v) for k, v in d.row().items()})


def print_summary(result: Result, out=sys.stdout) -> None:
    print(
        f"{'account (workspace)':36} {'period':22} {'report':24} {'keys':>6} {'match':>6} "
        f"{'exact!':>6} {'conv~':>6}  note",
        file=out,
    )
    for s in result.summaries:
        print(
            f"{s.account[:36]:36} {s.period[:22]:22} {s.report[:24]:24} {s.keys:>6} "
            f"{s.matched:>6} {s.exact_mismatches:>6} {s.conversion_mismatches:>6}  "
            f"{s.coverage_note}",
            file=out,
        )
    for w in result.warnings:
        print(f"\nWARNING: {w}", file=out)
    print(f"\nGoogle Ads API operations used: {result.operations}", file=out)
    print(
        "RESULT: impressions, clicks and cost match exactly."
        if result.ok
        else "RESULT: some impressions, clicks or cost differ; see the CSV.",
        file=out,
    )


def main() -> None:
    from getmatics.logging_setup import configure_logging
    from getmatics.metrics.service import parse_customer_id

    configure_logging("WARNING")
    p = argparse.ArgumentParser(
        prog="python -m getmatics.reconcile", description=__doc__.split("\n\n")[0]
    )
    p.add_argument("--preset", action="append", choices=PRESETS, default=[])
    p.add_argument("--start", type=date.fromisoformat)
    p.add_argument("--end", type=date.fromisoformat)
    p.add_argument("--workspace", type=uuid.UUID)
    p.add_argument("--account", help="customer id, e.g. 123-456-7890")
    p.add_argument("--report", action="append", choices=[r.name for r in DAILY_REPORTS])
    p.add_argument("--out", default="reconcile.csv")
    args = p.parse_args()
    periods = []
    if args.start or args.end:
        if not (args.start and args.end) or args.start > args.end:
            p.error("--start and --end go together, start first")
        periods.append(Period(f"{args.start}..{args.end}", args.start, args.end))
    if not periods and not args.preset:
        args.preset = ["last_7_days", "last_month", "last_6_months"]
    reports = [REPORTS[n] for n in args.report] if args.report else None

    async def go() -> Result:
        try:
            return await run(
                GoogleAdsRest(get_settings()),
                periods,
                args.preset,
                reports,
                args.workspace,
                parse_customer_id(args.account) if args.account else None,
            )
        finally:
            await get_engine().dispose()

    result = asyncio.run(go())
    write_csv(result, args.out)
    print_summary(result)
    print(f"Differences written to {args.out} ({len(result.differences)} rows).")
    sys.exit(0 if result.ok else 1)


if __name__ == "__main__":
    main()
