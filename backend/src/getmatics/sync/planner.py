"""Decide which sync jobs to queue, using as few Google Ads API operations as
possible (one operation per query page).

Modes:
  intraday  every 6 hours: campaign performance, last 3 days (fresh "today")
  daily     every 24 hours: settings + every report, last 30 days
            (Google keeps updating conversions for weeks after the click)
  weekly    every 7 days: settings + every report, last 90 days
  manual    "Sync now" or newly picked accounts: settings + every report, 14 days

Reports an account cannot have are skipped (no asset-group queries without
Performance Max, no product queries without Shopping or Performance Max, ...).
Backfill fetches 6 months per query, newest first; the worker queues the next
chunk when one finishes, which keeps coverage contiguous. Data older than 37
months is fetched once as monthly totals.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import and_, delete, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.billing import plans
from getmatics.db import system_session
from getmatics.integrations.meta_ads import reports as meta_reports
from getmatics.integrations.models import (
    GOOGLE_ADS_PROVIDER,
    META_ADS_PROVIDER,
    AdAccount,
    Integration,
    IntegrationStatus,
)
from getmatics.sync import dates
from getmatics.sync import tables as t
from getmatics.sync.reports import (
    CAMPAIGN_DAILY,
    DAILY_REPORTS,
    ENTITY_REPORTS,
    MONTHLY_REPORTS,
    Report,
)
from getmatics.tenancy.models import Workspace

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Catalogue:
    entity: list
    daily: list
    monthly: list


GOOGLE_CATALOGUE = Catalogue(ENTITY_REPORTS, DAILY_REPORTS, MONTHLY_REPORTS)
META_CATALOGUE = Catalogue(
    meta_reports.ENTITY_REPORTS, meta_reports.DAILY_REPORTS, meta_reports.MONTHLY_REPORTS
)


def catalogue(platform: str) -> Catalogue:
    """The reports synced for an ad account on this platform."""
    return META_CATALOGUE if platform == META_ADS_PROVIDER else GOOGLE_CATALOGUE


def report_named(platform: str, name: str):
    c = catalogue(platform)
    return next((r for r in [*c.entity, *c.daily, *c.monthly] if r.name == name), None)


@dataclass(frozen=True)
class Mode:
    name: str
    window_days: int
    every: timedelta | None  # None: only on request
    full: bool  # settings + every report; otherwise campaign performance only


MODES = {
    m.name: m
    for m in (
        Mode("intraday", 3, timedelta(hours=6), full=False),
        Mode("daily", 30, timedelta(hours=24), full=True),
        Mode("weekly", 90, timedelta(days=7), full=True),
        Mode("manual", 14, None, full=True),
    )
}
SCHEDULED = [name for name, m in MODES.items() if m.every is not None]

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


async def account_channels(session: AsyncSession, account_id: uuid.UUID) -> set[str]:
    """Channel types of the account's campaigns (removed ones included)."""
    rows = await session.scalars(
        select(t.campaigns.c.channel_type)
        .where(t.campaigns.c.ad_account_id == account_id)
        .distinct()
    )
    return {c for c in rows if c}


async def enqueue_next_backfill(
    session: AsyncSession, account: AdAccount, report: Report, today: date
) -> bool:
    if account.history_paused or not await plans.is_full(session, account.workspace_id):
        return False
    cov = (await coverage_for(session, account.id)).get(report.name)
    if cov is None:
        return False
    if not report.applies_to(await account_channels(session, account.id)):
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
        .join(Workspace, Workspace.id == AdAccount.workspace_id)
        .where(
            Workspace.archived_at.is_(None),  # archived workspaces stop syncing
            AdAccount.selected.is_(True),
            AdAccount.accessible.is_(True),
            Integration.status == IntegrationStatus.CONNECTED,
            # Sample-data workspaces (getmatics.demo_data) have nothing to fetch.
            Integration.provider.in_((GOOGLE_ADS_PROVIDER, META_ADS_PROVIDER)),
        )
    )
    if workspace_id is not None:
        stmt = stmt.where(AdAccount.workspace_id == workspace_id)
    return await plans.unlocked(session, list((await session.scalars(stmt)).all()))


async def plan(
    mode: str = "manual",
    workspace_id: uuid.UUID | None = None,
    now: datetime | None = None,
    only_new: bool = False,
) -> int:
    """Queue jobs for every selected account (optionally one workspace's).
    ``only_new``: skip accounts that already have data (e.g. re-saving a selection)."""
    m = MODES[mode]
    queued = 0
    async with system_session() as session:
        for account in await active_accounts(session, workspace_id):
            today = dates.account_today(account.time_zone, now)
            cov = await coverage_for(session, account.id)
            if only_new and "campaign_daily" in cov:
                continue
            channels = await account_channels(session, account.id)
            reports = catalogue(account.platform)
            if m.full:
                for report in reports.entity:
                    if report.applies_to(channels):
                        queued += await enqueue(session, account, report, "entities", today, today)
            start_limit = dates.daily_start(today, account.history_months)
            for report in reports.daily:
                if not report.applies_to(channels):
                    continue
                if not m.full and report.name != CAMPAIGN_DAILY.name:
                    continue
                recent_from = today - timedelta(days=m.window_days - 1)
                existing = cov.get(report.name)
                if existing and existing[1] < recent_from:
                    recent_from = existing[1] + timedelta(days=1)  # fill a gap
                recent_from = max(recent_from, start_limit)
                queued += await enqueue(session, account, report, "recent", recent_from, today)
                queued += await enqueue_next_backfill(session, account, report, today)
            months = dates.monthly_range(today, account.history_months)
            full = await plans.is_full(session, account.workspace_id)
            if months and full and not account.history_paused:
                for report in reports.monthly:
                    existing = cov.get(report.name)
                    if existing is None or existing[0] > months[0]:
                        queued += await enqueue(session, account, report, "monthly", *months)
    log.info("sync planned", extra={"mode": mode, "jobs": queued})
    return queued


async def queue_history(session: AsyncSession, account: AdAccount) -> int:
    """Queue the next history chunk of every report (after resuming the import)."""
    today = dates.account_today(account.time_zone)
    queued = 0
    reports = catalogue(account.platform)
    for report in reports.daily:
        queued += await enqueue_next_backfill(session, account, report, today)
    months = dates.monthly_range(today, account.history_months)
    full = await plans.is_full(session, account.workspace_id)
    if months and full and not account.history_paused:
        cov = await coverage_for(session, account.id)
        for report in reports.monthly:
            existing = cov.get(report.name)
            if existing is None or existing[0] > months[0]:
                queued += await enqueue(session, account, report, "monthly", *months)
    return queued


async def due_modes(now: datetime | None = None) -> list[str]:
    now = now or datetime.now(UTC)
    async with system_session() as session:
        last = dict(
            (
                await session.execute(
                    select(t.sync_schedule.c.mode, t.sync_schedule.c.last_planned_at)
                )
            ).all()
        )
    # Only scheduled modes: "manual" has no interval and runs on request only.
    return [
        name
        for name in SCHEDULED
        if last.get(name) is None or now - last[name] >= MODES[name].every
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
