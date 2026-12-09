"""Date helpers. Every date here is an ad account's own reporting date."""

from __future__ import annotations

import calendar
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from getmatics.integrations.models import MAX_DAILY_HISTORY_MONTHS


def account_today(time_zone: str | None, now: datetime | None = None) -> date:
    now = now or datetime.now(UTC)
    try:
        tz = ZoneInfo(time_zone) if time_zone else UTC
    except (ZoneInfoNotFoundError, ValueError):
        tz = UTC
    return now.astimezone(tz).date()


def add_months(day: date, months: int) -> date:
    month_index = day.year * 12 + day.month - 1 + months
    year, month = divmod(month_index, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def month_start(day: date) -> date:
    return day.replace(day=1)


def daily_start(today: date, history_months: int) -> date:
    """First day to import daily. Google keeps 37 months of daily data."""
    if history_months >= MAX_DAILY_HISTORY_MONTHS:
        return add_months(today, -MAX_DAILY_HISTORY_MONTHS) + timedelta(days=1)
    return add_months(today, -history_months)


def monthly_range(today: date, history_months: int) -> tuple[date, date] | None:
    """Months (first days) imported as monthly totals, older than the daily window."""
    if history_months <= MAX_DAILY_HISTORY_MONTHS:
        return None
    start = month_start(add_months(today, -history_months))
    end = add_months(month_start(daily_start(today, history_months)), -1)
    return (start, end) if start <= end else None


BACKFILL_MONTHS = 6  # per query: fewer API operations than month by month


def backfill_chunk(first_covered: date, target_start: date) -> tuple[date, date] | None:
    """The next older chunk to fetch: up to 6 calendar months before ``first_covered``."""
    if first_covered <= target_start:
        return None
    end = first_covered - timedelta(days=1)
    start = add_months(month_start(end), -(BACKFILL_MONTHS - 1))
    return max(target_start, start), end
