"""Sync status: two independent lines per account, so "up to date" never hides an
incomplete history.

  recent   are the latest days in, and fresh?   current | updating | behind |
                                                 failed | blocked | waiting
  history  has every report reached the requested start date?
                                                 complete | importing | incomplete |
                                                 paused | failed | waiting

``state`` (one word per account) and the workspace ``summary`` are derived from
these two, and every screen uses them, so the dashboard and Data sources agree.

A failed job counts until it is resolved: for recent data, until the report syncs
successfully afterwards; for history, until the missing range is imported or a
retry of the same range succeeds.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from getmatics.integrations.meta_ads import reports as meta_reports
from getmatics.sync import dates
from getmatics.sync.reports import DAILY_REPORTS, MONTHLY_REPORTS, REPORTS

RECENT_MAX_AGE = timedelta(hours=30)  # daily sync runs every 24 hours
FAILED_LOOKBACK = timedelta(days=30)
RECENT_KINDS = ("recent", "entities")
HISTORY_KINDS = ("backfill", "monthly")

CONNECTION_BLOCKS = {
    "needs_reconnect": "Google refused the saved sign-in. Reconnect Google Ads to resume.",
    "error": "Google Ads refused access for this login. See Integrations.",
    "disconnected": "Google Ads is disconnected, so nothing new is imported.",
}


@dataclass
class Job:
    id: uuid.UUID
    report: str
    kind: str
    status: str
    date_from: date
    date_to: date
    created_at: datetime
    finished_at: datetime | None
    last_error: str | None


def _title(report: str) -> str:
    if report in REPORTS:
        return REPORTS[report].title
    meta = meta_reports.REPORTS.get(report)
    return meta.title if meta else report


def unresolved_failures(jobs: list[Job], coverage: dict[str, dict[str, Any]], now: datetime):
    """Failed jobs that still matter (see module docstring)."""
    out = []
    for j in jobs:
        if j.status != "failed" or (j.finished_at and now - j.finished_at > FAILED_LOOKBACK):
            continue
        cov = coverage.get(j.report)
        later = [
            o
            for o in jobs
            if o.report == j.report
            and o.created_at > j.created_at
            and o.status in ("queued", "running", "done")
        ]
        if j.kind in RECENT_KINDS:
            synced = cov["last_synced_at"] if cov else None
            if synced and j.finished_at and synced > j.finished_at:
                continue
            if any(o.kind in RECENT_KINDS for o in later):
                continue
        else:
            if cov and cov["first_date"] <= j.date_from:
                continue
            if any((o.date_from, o.date_to) == (j.date_from, j.date_to) for o in later):
                continue
        out.append(j)
    return out


def account_status(
    *,
    history_months: int,
    history_paused: bool,
    time_zone: str | None,
    accessible: bool,
    connection: str | None,
    channels: set[str],
    coverage: dict[str, dict[str, Any]],
    jobs: list[Job],
    now: datetime | None = None,
    report_list: list | None = None,
    platform_name: str = "Google",
) -> dict[str, Any]:
    """report_list: the account's daily and monthly reports (default: Google Ads')."""
    now = now or datetime.now(UTC)
    today = dates.account_today(time_zone, now)
    target = dates.daily_start(today, history_months)
    months = dates.monthly_range(today, history_months)
    failed = unresolved_failures(jobs, coverage, now)
    open_jobs = [j for j in jobs if j.status in ("queued", "running")]
    main = coverage.get("campaign_daily")

    # --- recent data
    block = None
    if connection in CONNECTION_BLOCKS:
        block = CONNECTION_BLOCKS[connection]
    elif not accessible:
        block = f"The connected {platform_name} login can no longer open this account."
    recent_failed = [j for j in failed if j.kind in RECENT_KINDS]
    if block:
        recent, recent_detail = "blocked", block
    elif main is None:
        recent = "updating" if open_jobs else "waiting"
        recent_detail = (
            "The first import is running." if open_jobs else "Nothing has been imported yet."
        )
    elif recent_failed:
        recent = "failed"
        recent_detail = (
            f"{len(recent_failed)} recent import{'s' if len(recent_failed) != 1 else ''} failed."
        )
    elif any(j.kind in RECENT_KINDS for j in open_jobs):
        recent, recent_detail = "updating", "Refreshing the latest days."
    elif main["last_date"] < today - timedelta(days=1) or (
        main["last_synced_at"] and now - main["last_synced_at"] > RECENT_MAX_AGE
    ):
        recent = "behind"
        recent_detail = f"Latest imported day is {main['last_date']:%d %b %Y}."
    else:
        recent, recent_detail = "current", "The latest days are imported."

    # --- history, per applicable report
    reports = []
    for r in report_list if report_list is not None else [*DAILY_REPORTS, *MONTHLY_REPORTS]:
        if r.kind == "monthly" and not months:
            continue
        applies = r.applies_to(channels)
        wanted_from = months[0] if r.kind == "monthly" and months else target
        cov = coverage.get(r.name)
        complete = bool(cov) and cov["first_date"] <= wanted_from
        mine = [j for j in failed if j.report == r.name]
        busy = [j for j in open_jobs if j.report == r.name]
        if not applies:
            st = "not_applicable"
        elif complete:
            st = "complete"
        elif mine:
            st = "failed"
        elif busy:
            st = "importing"
        elif history_paused:
            st = "paused"
        elif cov is None:
            st = "waiting"
        else:
            st = "incomplete"
        reports.append(
            {
                "report": r.name,
                "title": r.title,
                "kind": r.kind,
                "applies": applies,
                "requested_from": wanted_from,
                "first_date": cov["first_date"] if cov else None,
                "last_date": cov["last_date"] if cov else None,
                "last_synced_at": cov["last_synced_at"] if cov else None,
                "state": st,
            }
        )
    applicable = [r for r in reports if r["applies"]]
    done = sum(1 for r in applicable if r["state"] == "complete")
    hist_failed = [j for j in failed if j.kind in HISTORY_KINDS]
    if main is None:
        history = "waiting"
    elif done == len(applicable):
        history = "complete"
    elif hist_failed:
        history = "failed"
    elif any(j.kind in HISTORY_KINDS for j in open_jobs) or any(
        r["state"] == "importing" for r in applicable
    ):
        history = "importing"
    elif history_paused:
        history = "paused"
    else:
        history = "incomplete"

    wanted = (today - target).days + 1
    progress = 0
    if main:
        have = (min(main["last_date"], today) - max(main["first_date"], target)).days + 1
        progress = max(0, min(100, round(100 * have / wanted)))
    history_detail = {
        "complete": f"Every report reaches {target:%d %b %Y} ({history_months} months).",
        "importing": f"{done} of {len(applicable)} reports reach {target:%d %b %Y}; importing.",
        "incomplete": f"{done} of {len(applicable)} reports reach {target:%d %b %Y}; the "
        "rest continues at the next scheduled sync.",
        "paused": f"Paused at {done} of {len(applicable)} reports. Recent data keeps syncing.",
        "failed": f"{len(hist_failed)} history import{'s' if len(hist_failed) != 1 else ''} "
        "failed. Retry them below.",
        "waiting": "Starts after the first recent import.",
    }[history]

    # --- one word for the account
    if recent in ("blocked", "failed") or history == "failed":
        state = "attention"
    elif recent == "waiting" or (recent == "updating" and main is None):
        state = "waiting"
    elif recent == "updating" or history == "importing":
        state = "importing"
    elif recent == "current" and history == "complete":
        state = "up_to_date"
    else:
        state = "partial"
    return {
        "state": state,
        "recent": {"state": recent, "detail": recent_detail},
        "history": {
            "state": history,
            "detail": history_detail,
            "paused": history_paused,
            "complete_reports": done,
            "applicable_reports": len(applicable),
        },
        "progress": progress,
        "target_from": target,
        "reports": reports,
        "failed_jobs": [
            {
                "id": j.id,
                "report": j.report,
                "title": _title(j.report),
                "kind": j.kind,
                "date_from": j.date_from,
                "date_to": j.date_to,
                "finished_at": j.finished_at,
                "error": (j.last_error or "")[:300] or None,
            }
            for j in failed
        ],
        "open_jobs": len(open_jobs),
    }


SUMMARY_ORDER = ["attention", "waiting", "importing", "partial", "up_to_date"]


def summarize(accounts: list[dict[str, Any]]) -> dict[str, Any]:
    """One state for the workspace: the worst account wins."""
    if not accounts:
        return {"state": "none", "importing": False, "message": "No ad accounts selected."}
    worst = min((a["state"] for a in accounts), key=SUMMARY_ORDER.index)
    n = sum(1 for a in accounts if a["state"] == worst)
    of = f"{n} of {len(accounts)} account{'s' if len(accounts) != 1 else ''}"
    message = {
        "attention": f"{of} {'needs' if n == 1 else 'need'} attention.",
        "waiting": f"{of} waiting for the first import.",
        "importing": f"Importing: {of}.",
        "partial": f"{of}: recent data or history is incomplete.",
        "up_to_date": "Recent data is current and history is complete.",
    }[worst]
    return {
        "state": worst,
        "importing": any(a["state"] in ("importing", "waiting") for a in accounts),
        "message": message,
    }
