"""Decide which sync jobs to queue.

Modes (how far back each run re-fetches, to catch late conversions):
  incremental  every 6 hours, last 14 days
  nightly      every 24 hours, last 30 days
  weekly       every 7 days, last 90 days

Each run also refreshes the entity reports (campaigns, ads, ...). Backfill runs one
calendar month at a time per report, newest first, so recent data is usable
first; the worker queues the next month when one finishes, which keeps coverage
contiguous. Data older than 37 months is fetched once as monthly totals.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import and_, delete, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.db import system_session
from getmatics.integrations.models import AdAccount, Integration, IntegrationStatus
from getmatics.sync import dates
from getmatics.sync import tables as t
from getmatics.sync.reports import DAILY_REPORTS, ENTITY_REPORTS, MONTHLY_REPORTS, Report

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Mode:
    name: str
    window_days: int
    every: timedelta


MODES = {
    m.name: m
    for m in (
        Mode("incremental", 14, timedelta(hours=6)),
        Mode("nightly", 30, timedelta(hours=24)),
        Mode("weekly", 90, timedelta(days=7)),
    )
}

# Monthly totals are one cheap query, so they come before the long daily backfill.
PRIORITY = {"entities": 0, "recent": 1, "monthly": 2, "backfill": 3}


async def enqueue(
    session: AsyncSession,
    account: AdAccount,
    report: Report,
    kind: str,
    date_from: date,
    date_to: date,
) -> bool:
    """Queue a job unless the same one is already open. Returns True if queued."""
    stmt = (
        insert(t.sync_jobs)
        .values(
            id=uuid.uuid4(),
            workspace_id=account.workspace_id,
            ad_account_id=account.id,
            report=report.name,
            kind=kind,
            date_from=date_from,
            date_to=date_to,
            priority=PRIORITY[kind],
        )
        .on_conflict_do_nothing(
            index_elements=["ad_account_id", "report", "date_from", "date_to"],
            index_where=text("status IN ('queued', 'running')"),
        )
        .returning(t.sync_jobs.c.id)
    )
    return (await session.execute(stmt)).first() is not None


async def coverage_for(
    session: AsyncSession, account_id: uuid.UUID
) -> dict[str, tuple[date, date]]:
    rows = await session.execute(
        select(
            t.data_coverage.c.report, t.data_coverage.c.first_date, t.data_coverage.c.last_date
        ).where(t.data_coverage.c.ad_account_id == account_id)
    )
    return {r.report: (r.first_date, r.last_date) for r in rows}


async def enqueue_next_backfill(
    session: AsyncSession, account: AdAccount, report: Report, today: date
) -> bool:
    cov = (await coverage_for(session, account.id)).get(report.name)
    if cov is None:
        return False
    chunk = dates.backfill_chunk(cov[0], dates.daily_start(today, account.history_months))
    if chunk is None:
        return False
    return await enqueue(session, account, report, "backfill", *chunk)


async def active_accounts(
    session: AsyncSession, workspace_id: uuid.UUID | None = None
) -> list[AdAccount]:
    stmt = (
        select(AdAccount)
        .join(Integration, Integration.id == AdAccount.integration_id)
        .where(
            AdAccount.selected.is_(True),
            AdAccount.accessible.is_(True),
            Integration.status == IntegrationStatus.CONNECTED,
        )
    )
    if workspace_id is not None:
        stmt = stmt.where(AdAccount.workspace_id == workspace_id)
    return list((await session.scalars(stmt)).all())


async def plan(
    mode: str = "incremental",
    workspace_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> int:
    """Queue jobs for every selected account (optionally one workspace's)."""
    m = MODES[mode]
    queued = 0
    async with system_session() as session:
        for account in await active_accounts(session, workspace_id):
            today = dates.account_today(account.time_zone, now)
            for report in ENTITY_REPORTS:
                queued += await enqueue(session, account, report, "entities", today, today)
            cov = await coverage_for(session, account.id)
            start_limit = dates.daily_start(today, account.history_months)
            for report in DAILY_REPORTS:
                recent_from = today - timedelta(days=m.window_days - 1)
                existing = cov.get(report.name)
                if existing and existing[1] < recent_from:
                    recent_from = existing[1] + timedelta(days=1)  # fill a gap
                recent_from = max(recent_from, start_limit)
                queued += await enqueue(session, account, report, "recent", recent_from, today)
                queued += await enqueue_next_backfill(session, account, report, today)
            months = dates.monthly_range(today, account.history_months)
            if months:
                for report in MONTHLY_REPORTS:
                    existing = cov.get(report.name)
                    if existing is None or existing[0] > months[0]:
                        queued += await enqueue(session, account, report, "monthly", *months)
    log.info("sync planned", extra={"mode": mode, "jobs": queued})
    return queued


async def due_modes(now: datetime | None = None) -> list[str]:
    now = now or datetime.now(UTC)
    async with system_session() as session:
        last = dict(
            (
                await session.execute(
                    select(t.sync_schedule.c.mode, t.sync_schedule.c.last_planned_at)
                )
            )
            .tuples()
            .all()
        )
    return [
        name for name, m in MODES.items() if last.get(name) is None or now - last[name] >= m.every
    ]


async def plan_due(now: datetime | None = None) -> int:
    """Plan every mode whose time has come; the widest window wins for this run."""
    now = now or datetime.now(UTC)
    due = await due_modes(now)
    if not due:
        return 0
    widest = max(due, key=lambda name: MODES[name].window_days)
    queued = await plan(widest, now=now)
    async with system_session() as session:
        for name in due:
            await session.execute(
                insert(t.sync_schedule)
                .values(mode=name, last_planned_at=now)
                .on_conflict_do_update(index_elements=["mode"], set_={"last_planned_at": now})
            )
        # Housekeeping: forget finished jobs after 30 days.
        await session.execute(
            delete(t.sync_jobs).where(
                and_(
                    t.sync_jobs.c.status.in_(["done", "cancelled"]),
                    t.sync_jobs.c.finished_at < now - timedelta(days=30),
                )
            )
        )
    return queued
