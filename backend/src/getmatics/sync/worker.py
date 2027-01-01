"""Drain the sync job queue: claim a job, fetch its report from Google, replace
the rows for that range, update coverage, then queue the next backfill month.

Several workers can run at once (jobs are claimed with SKIP LOCKED). All database
work runs in system sessions; every statement is filtered by the job's account.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert

from getmatics.config import get_settings
from getmatics.db import system_session
from getmatics.integrations import crypto
from getmatics.integrations.google_ads.gateway import (
    GoogleAdsApiError,
    GoogleAdsGateway,
    GoogleError,
    ReconnectNeeded,
)
from getmatics.integrations.meta_ads import reports as meta_reports
from getmatics.integrations.meta_ads.gateway import (
    ALL_AD_STATUSES,
    MetaAdsGateway,
    MetaApiError,
    MetaError,
    MetaReconnectNeeded,
)
from getmatics.integrations.models import (
    META_ADS_PROVIDER,
    AdAccount,
    Integration,
    IntegrationCredential,
    IntegrationStatus,
)
from getmatics.sync import dates, planner
from getmatics.sync import tables as t
from getmatics.sync.reports import Report

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
STALE_AFTER = timedelta(minutes=30)
PROVIDER = "google_ads"
_METRIC_COLUMNS = (
    "impressions",
    "clicks",
    "cost_micros",
    "conversions",
    "conversions_value",
    "all_conversions",
    "all_conversions_value",
)


@dataclass
class RunStats:
    done: int = 0
    failed: int = 0
    retried: int = 0
    rows: int = 0
    stopped_for_quota: bool = False
    errors: list[str] = field(default_factory=list)


class QuotaReached(Exception):
    pass


def _next_utc_midnight(now: datetime) -> datetime:
    return datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), UTC) + timedelta(
        minutes=5
    )


def _merge(report: Report, rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Combine rows that share a primary key: sum metrics for facts, keep the last
    entity row. Google can split one key across rows (e.g. by hidden segments)."""
    keys = [c.name for c in report.table.primary_key.columns if c.name != "ad_account_id"]
    metrics = [c for c in _METRIC_COLUMNS if c in report.table.c]
    merged: dict[tuple, dict[str, Any]] = {}
    for row in rows:
        key = tuple(row.get(k) for k in keys)
        if any(v is None for v in key):
            continue
        current = merged.get(key)
        if current is None or report.kind == "entity":
            merged[key] = dict(row)
            continue
        for col in metrics:
            current[col] = (current.get(col) or Decimal(0)) + (row.get(col) or Decimal(0))
    return list(merged.values())


class Worker:
    def __init__(self, gateway: GoogleAdsGateway, meta: MetaAdsGateway | None = None):
        self.gateway = gateway
        self.meta = meta
        self.settings = get_settings()
        self._tokens: dict[uuid.UUID, str] = {}

    # --- queue ------------------------------------------------------------------

    async def _claim(self) -> dict[str, Any] | None:
        async with system_session() as s:
            row = (
                (
                    await s.execute(
                        text(
                            """
                        UPDATE sync_jobs SET status = 'running', started_at = now(),
                               attempts = attempts + 1
                        WHERE id = (
                          SELECT id FROM sync_jobs
                          WHERE status = 'queued' AND run_after <= now()
                          ORDER BY priority, date_to DESC, created_at
                          LIMIT 1 FOR UPDATE SKIP LOCKED)
                        RETURNING *
                        """
                        )
                    )
                )
                .mappings()
                .first()
            )
        return dict(row) if row else None

    async def _finish(self, job_id: uuid.UUID, **values: Any) -> None:
        async with system_session() as s:
            await s.execute(update(t.sync_jobs).where(t.sync_jobs.c.id == job_id).values(**values))

    async def requeue_stale(self) -> None:
        async with system_session() as s:
            await s.execute(
                update(t.sync_jobs)
                .where(
                    t.sync_jobs.c.status == "running",
                    t.sync_jobs.c.started_at < datetime.now(UTC) - STALE_AFTER,
                )
                .values(status="queued")
            )

    # --- quota ------------------------------------------------------------------

    async def _operations_today(self) -> int:
        async with system_session() as s:
            used = await s.scalar(
                select(t.api_usage.c.operations).where(
                    t.api_usage.c.day == datetime.now(UTC).date(),
                    t.api_usage.c.provider == PROVIDER,
                )
            )
        return used or 0

    async def _count_operations(self, n: int, provider: str = PROVIDER) -> None:
        if n <= 0:
            return
        async with system_session() as s:
            await s.execute(
                insert(t.api_usage)
                .values(day=datetime.now(UTC).date(), provider=provider, operations=n)
                .on_conflict_do_update(
                    index_elements=["day", "provider"],
                    set_={"operations": t.api_usage.c.operations + n},
                )
            )

    # --- one job ----------------------------------------------------------------

    async def _load(self, job: dict[str, Any]):
        async with system_session() as s:
            row = (
                await s.execute(
                    select(AdAccount, Integration, IntegrationCredential)
                    .join(Integration, Integration.id == AdAccount.integration_id)
                    .outerjoin(
                        IntegrationCredential,
                        IntegrationCredential.integration_id == Integration.id,
                    )
                    .where(
                        AdAccount.id == job["ad_account_id"],
                        AdAccount.workspace_id == job["workspace_id"],
                    )
                )
            ).first()
        return row

    async def _access_token(self, integration: Integration, credential) -> str:
        token = self._tokens.get(integration.id)
        if token is None:
            refresh = crypto.decrypt(credential.refresh_token_encrypted)
            token = await self.gateway.access_token(refresh)
            self._tokens[integration.id] = token
        return token

    async def _access_removed(self, integration: Integration, credential) -> bool:
        """After Google refused an access token (HTTP 401): is the login itself gone?"""
        self._tokens.pop(integration.id, None)
        try:
            await self._access_token(integration, credential)
        except ReconnectNeeded:
            return True
        except GoogleError:
            return False
        return False

    async def _write(self, job: dict[str, Any], report: Report, rows: list[dict[str, Any]]) -> None:
        table = report.table
        owner = {"workspace_id": job["workspace_id"], "ad_account_id": job["ad_account_id"]}
        records = [{**owner, **report.scope, **r} for r in _merge(report, rows)]
        async with system_session() as s:
            if report.kind == "entity":
                for i in range(0, len(records), 1000):
                    stmt = insert(table).values(records[i : i + 1000])
                    pk = [c.name for c in table.primary_key.columns]
                    updates = {
                        c.name: stmt.excluded[c.name]
                        for c in table.columns
                        if c.name not in pk and c.name != "synced_at"
                    }
                    updates["synced_at"] = func.now()
                    await s.execute(stmt.on_conflict_do_update(index_elements=pk, set_=updates))
            else:
                date_col = table.c.month if report.kind == "monthly" else table.c.date
                conditions = [
                    table.c.ad_account_id == job["ad_account_id"],
                    date_col.between(job["date_from"], job["date_to"]),
                    *(table.c[k] == v for k, v in report.scope.items()),
                ]
                await s.execute(delete(table).where(and_(*conditions)))
                for i in range(0, len(records), 1000):
                    await s.execute(insert(table).values(records[i : i + 1000]))
            await self._update_coverage(s, job, report)

    async def _update_coverage(self, s, job: dict[str, Any], report: Report) -> None:
        c = t.data_coverage.c
        now = datetime.now(UTC)
        current = (
            await s.execute(
                select(c.first_date, c.last_date).where(
                    c.ad_account_id == job["ad_account_id"], c.report == report.name
                )
            )
        ).first()
        start, end = job["date_from"], job["date_to"]
        if report.kind == "entity":
            first, last = start, end
        elif current is None:
            first, last = start, end
        else:
            first, last = current.first_date, current.last_date
            # Extend only when the new range touches the covered one (no gaps).
            if start <= last + timedelta(days=1) and end >= first - timedelta(days=1):
                first, last = min(first, start), max(last, end)
        await s.execute(
            insert(t.data_coverage)
            .values(
                workspace_id=job["workspace_id"],
                ad_account_id=job["ad_account_id"],
                report=report.name,
                first_date=first,
                last_date=last,
                last_synced_at=now,
            )
            .on_conflict_do_update(
                index_elements=["ad_account_id", "report"],
                set_={"first_date": first, "last_date": last, "last_synced_at": now},
            )
        )

    async def _mark_integration(self, integration_id: uuid.UUID, status, message: str) -> None:
        async with system_session() as s:
            await s.execute(
                update(Integration)
                .where(Integration.id == integration_id)
                .values(status=status, last_error=message)
            )
            account_ids = select(AdAccount.id).where(AdAccount.integration_id == integration_id)
            await s.execute(
                update(t.sync_jobs)
                .where(
                    t.sync_jobs.c.ad_account_id.in_(account_ids),
                    t.sync_jobs.c.status == "queued",
                )
                .values(status="cancelled", last_error=message, finished_at=func.now())
            )

    async def process(self, job: dict[str, Any], stats: RunStats) -> None:
        now = datetime.now(UTC)
        loaded = await self._load(job)
        report = planner.report_named(loaded[0].platform, job["report"]) if loaded else None
        if report is None or loaded is None:
            await self._finish(
                job["id"],
                status="cancelled",
                finished_at=now,
                last_error="Unknown report or account",
            )
            return
        account, integration, credential = loaded
        if (
            not account.selected
            or not account.accessible
            or integration.status != IntegrationStatus.CONNECTED
            or credential is None
        ):
            await self._finish(
                job["id"],
                status="cancelled",
                finished_at=now,
                last_error="Account is no longer selected or connected",
            )
            return

        if account.platform == META_ADS_PROVIDER:
            await self._process_meta(job, report, account, integration, credential, stats)
            return

        if await self._operations_today() >= self.settings.google_ads_daily_operation_limit:
            await self._finish(
                job["id"],
                status="queued",
                attempts=job["attempts"] - 1,
                run_after=_next_utc_midnight(now),
                last_error="Daily Google Ads API limit reached; continues tomorrow",
            )
            raise QuotaReached

        before = getattr(self.gateway, "request_count", None)
        try:
            token = await self._access_token(integration, credential)
            raw = await self.gateway.search(
                token,
                account.customer_id,
                account.login_customer_id,
                report.gaql(job["date_from"], job["date_to"]),
            )
        except ReconnectNeeded as exc:
            await self._finish(job["id"], status="failed", finished_at=now, last_error=str(exc))
            await self._mark_integration(
                integration.id, IntegrationStatus.NEEDS_RECONNECT, str(exc)
            )
            stats.failed += 1
            return
        except GoogleAdsApiError as exc:
            await self._count_operations(1)
            if exc.quota:
                await self._finish(
                    job["id"],
                    status="queued",
                    attempts=job["attempts"] - 1,
                    run_after=_next_utc_midnight(now),
                    last_error=str(exc),
                )
                raise QuotaReached from exc
            if exc.http_status == 401 and await self._access_removed(integration, credential):
                message = (
                    "Google no longer accepts this connection (access was removed or expired). "
                    "Please reconnect Google Ads."
                )
                await self._finish(job["id"], status="failed", finished_at=now, last_error=message)
                await self._mark_integration(
                    integration.id, IntegrationStatus.NEEDS_RECONNECT, message
                )
                stats.failed += 1
                return
            if exc.fatal:
                await self._finish(job["id"], status="failed", finished_at=now, last_error=str(exc))
                await self._mark_integration(integration.id, IntegrationStatus.ERROR, str(exc))
                stats.failed += 1
                return
            await self._retry_or_fail(job, str(exc), stats, retry=exc.retryable)
            return
        except GoogleError as exc:  # network, Google outage
            await self._retry_or_fail(job, str(exc), stats, retry=True)
            return
        after = getattr(self.gateway, "request_count", None)
        await self._count_operations(after - before if before is not None else 1)

        rows = [m for m in (report.map_row(r) for r in raw) if m is not None]
        await self._done(job, report, account, rows, stats)

    async def _done(self, job, report, account: AdAccount, rows: list[dict], stats) -> None:
        await self._write(job, report, rows)
        await self._finish(
            job["id"], status="done", finished_at=datetime.now(UTC), rows=len(rows), last_error=None
        )
        stats.done += 1
        stats.rows += len(rows)

        if report.kind == "daily":
            async with system_session() as s:
                today = dates.account_today(account.time_zone)
                await planner.enqueue_next_backfill(s, account, report, today)

    # --- Meta Ads ----------------------------------------------------------------

    async def _meta_fetch(
        self, token: str, report: meta_reports.MetaReport, account: AdAccount, job
    ) -> list[dict[str, Any]]:
        assert self.meta is not None
        if report.kind == "entity":
            if report.edge is None:
                return [{}]
            path = f"act_{account.customer_id}/{report.edge}"
            params = {
                **report.params,
                # Deleted and archived objects too: their spend is in the figures.
                "effective_status": json.dumps(ALL_AD_STATUSES),
            }
            try:
                return await self.meta.get_all(token, path, params)
            except MetaApiError as exc:
                if exc.code != 100:
                    raise
                return await self.meta.get_all(token, path, report.params)
        return await self.meta.insights(
            token, account.customer_id, report.insight_params(), job["date_from"], job["date_to"]
        )

    async def _process_meta(self, job, report, account, integration, credential, stats) -> None:
        now = datetime.now(UTC)
        if self.meta is None:
            await self._finish(
                job["id"],
                status="queued",
                attempts=job["attempts"] - 1,
                run_after=now + timedelta(minutes=10),
                last_error="This sync worker cannot reach Meta yet",
            )
            return
        if credential.expires_at is not None and credential.expires_at <= now:
            message = "The Meta connection expired. Please reconnect Meta Ads."
            await self._finish(job["id"], status="failed", finished_at=now, last_error=message)
            await self._mark_integration(integration.id, IntegrationStatus.NEEDS_RECONNECT, message)
            stats.failed += 1
            return
        before = self.meta.request_count
        try:
            token = crypto.decrypt(credential.refresh_token_encrypted)
            raw = await self._meta_fetch(token, report, account, job)
        except MetaReconnectNeeded as exc:
            await self._finish(job["id"], status="failed", finished_at=now, last_error=str(exc))
            await self._mark_integration(
                integration.id, IntegrationStatus.NEEDS_RECONNECT, str(exc)
            )
            stats.failed += 1
            return
        except MetaApiError as exc:
            await self._count_operations(self.meta.request_count - before, META_ADS_PROVIDER)
            if exc.rate_limited:
                # Not the job's fault: wait as long as Meta asks (at least 5 minutes).
                await self._finish(
                    job["id"],
                    status="queued",
                    attempts=job["attempts"] - 1,
                    run_after=now + timedelta(minutes=max(5, exc.retry_after_minutes)),
                    last_error=str(exc),
                )
                stats.retried += 1
                return
            await self._retry_or_fail(job, str(exc), stats, retry=exc.retryable)
            return
        except MetaError as exc:  # network, Meta outage
            await self._retry_or_fail(job, str(exc), stats, retry=True)
            return
        await self._count_operations(self.meta.request_count - before, META_ADS_PROVIDER)
        ctx = meta_reports.Context(
            counted=meta_reports.counted_events(account.conversion_events),
            currency=account.currency_code,
        )
        rows = [m for r in raw for m in report.map_rows(r, ctx)]
        await self._done(job, report, account, rows, stats)

    async def _retry_or_fail(self, job, message: str, stats: RunStats, retry: bool) -> None:
        now = datetime.now(UTC)
        if retry and job["attempts"] < MAX_ATTEMPTS:
            await self._finish(
                job["id"],
                status="queued",
                last_error=message,
                run_after=now + timedelta(minutes=2 ** job["attempts"]),
            )
            stats.retried += 1
        else:
            await self._finish(job["id"], status="failed", finished_at=now, last_error=message)
            stats.failed += 1
            stats.errors.append(f"{job['report']}: {message}")
        log.warning("sync job error", extra={"report": job["report"], "error": message})

    # --- loop -------------------------------------------------------------------

    async def run(self, max_seconds: float = 3000, max_jobs: int | None = None) -> RunStats:
        stats = RunStats()
        await self.requeue_stale()
        started = time.monotonic()
        handled = 0
        while time.monotonic() - started < max_seconds:
            if max_jobs is not None and handled >= max_jobs:
                break
            job = await self._claim()
            if job is None:
                break
            handled += 1
            try:
                await self.process(job, stats)
            except QuotaReached:
                stats.stopped_for_quota = True
                log.warning("google ads daily quota reached; stopping until tomorrow")
                break
            except Exception as exc:  # noqa: BLE001 - one bad job must not stop the run
                log.exception("sync job crashed", extra={"report": job["report"]})
                await self._retry_or_fail(
                    job, f"Internal error: {type(exc).__name__}", stats, retry=True
                )
        self._tokens.clear()
        if handled:
            log.info(
                "sync run finished",
                extra={"done": stats.done, "failed": stats.failed, "rows": stats.rows},
            )
        return stats
