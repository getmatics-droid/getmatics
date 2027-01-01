"""Data-quality tags for an answer: is the data for this period complete?

complete     every day is imported and settled
partial      includes today, or the last 14 days whose conversions Google may still
             update, or only part of the period is imported (the rest is missing,
             never counted as zero)
pending      the import for this period is still running
outdated     the last sync is older than the schedule allows
unavailable  nothing imported for this period
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.sync import dates
from getmatics.sync import tables as t

ORDER = ["complete", "partial", "outdated", "pending", "unavailable"]
LATE_CONVERSION_DAYS = 14
# Meta credits conversions to the click or view (account attribution setting, 7-day
# click by default), so recent days keep rising for about a week.
META_LATE_CONVERSION_DAYS = 7
MAX_AGE = {"campaign_daily": timedelta(hours=8)}
DEFAULT_MAX_AGE = timedelta(hours=30)


# Reports a Meta Ads account has (see integrations/meta_ads/reports.py); keyword,
# search-term, product, asset-group, hour and monthly reports are Google Ads only.
META_REPORTS = frozenset(
    {
        "campaigns",
        "ad_groups",
        "ads",
        "conversion_actions",
        "campaign_daily",
        "conversion_action_daily",
        "ad_group_daily",
        "ad_daily",
        "device_daily",
        "country_daily",
        "platform_daily",
    }
)


def has_report(platform: str, report: str) -> bool:
    if platform == "meta_ads":
        return report in META_REPORTS
    return report != "platform_daily"


@dataclass
class AccountRef:
    id: uuid.UUID
    customer_id: str
    name: str | None
    currency: str | None
    time_zone: str | None
    platform: str = "google_ads"


@dataclass
class Quality:
    status: str = "complete"
    warnings: list[str] = field(default_factory=list)
    coverage: list[dict] = field(default_factory=list)
    last_synced_at: datetime | None = None

    def worsen(self, status: str, warning: str | None = None) -> None:
        if ORDER.index(status) > ORDER.index(self.status):
            self.status = status
        if warning and warning not in self.warnings:
            self.warnings.append(warning)

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "warnings": self.warnings,
            "coverage": self.coverage,
            "last_synced_at": self.last_synced_at,
        }


async def assess(
    session: AsyncSession,
    accounts: list[AccountRef],
    report: str,
    start: date,
    end: date,
    now: datetime | None = None,
) -> Quality:
    now = now or datetime.now(UTC)
    q = Quality()
    ids = [a.id for a in accounts]
    cov = {
        r.ad_account_id: r
        for r in (
            await session.execute(
                select(t.data_coverage).where(
                    t.data_coverage.c.ad_account_id.in_(ids), t.data_coverage.c.report == report
                )
            )
        ).all()
    }
    open_jobs = set(
        (
            await session.scalars(
                select(t.sync_jobs.c.ad_account_id)
                .where(
                    t.sync_jobs.c.ad_account_id.in_(ids),
                    t.sync_jobs.c.report == report,
                    t.sync_jobs.c.status.in_(["queued", "running"]),
                )
                .group_by(t.sync_jobs.c.ad_account_id)
                .having(func.count() > 0)
            )
        ).all()
    )
    max_age = MAX_AGE.get(report, DEFAULT_MAX_AGE)
    for a in accounts:
        if not has_report(a.platform, report):
            continue  # e.g. keywords for a Meta account: nothing missing
        label = a.name or a.customer_id
        c = cov.get(a.id)
        today = dates.account_today(a.time_zone, now)
        if c is None:
            q.coverage.append({"account": a.customer_id, "from": None, "to": None})
            if a.id in open_jobs:
                q.worsen("pending", f"{label}: the first import is still running.")
            else:
                q.worsen("unavailable", f"{label}: no data has been imported yet.")
            continue
        q.coverage.append(
            {
                "account": a.customer_id,
                "from": c.first_date,
                "to": c.last_date,
                "last_synced_at": c.last_synced_at,
            }
        )
        if q.last_synced_at is None or c.last_synced_at > q.last_synced_at:
            q.last_synced_at = c.last_synced_at
        if end < c.first_date or start > c.last_date:
            if a.id in open_jobs and end < c.first_date:
                q.worsen("pending", f"{label}: data for this period is still being imported.")
            else:
                q.worsen(
                    "unavailable",
                    f"{label}: data is available from {c.first_date} to {c.last_date} only.",
                )
            continue
        if start < c.first_date:
            status = "pending" if a.id in open_jobs else "partial"
            q.worsen(
                status,
                f"{label}: data starts on {c.first_date}; earlier days are missing "
                "(not zero)" + (" and still importing." if status == "pending" else "."),
            )
        if end > c.last_date and c.last_date < today:
            q.worsen("partial", f"{label}: data ends on {c.last_date}; later days are missing.")
        if now - c.last_synced_at > max_age:
            q.worsen("outdated", f"{label}: last synced {c.last_synced_at:%Y-%m-%d %H:%M} UTC.")
        if end >= today:
            q.worsen("partial", "Today is not over yet, so today's figures are incomplete.")
        elif a.platform == "meta_ads":
            if end >= today - timedelta(days=META_LATE_CONVERSION_DAYS - 1):
                q.worsen(
                    "partial",
                    f"Meta conversions from the last {META_LATE_CONVERSION_DAYS} days may "
                    "still go up as Meta credits late conversions to earlier ads.",
                )
        elif end >= today - timedelta(days=LATE_CONVERSION_DAYS - 1):
            q.worsen(
                "partial",
                "Conversions from the last 14 days may still go up as Google records "
                "late conversions.",
            )
    return q
