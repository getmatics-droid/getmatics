"""P0-F: recent data and historical import are separate states, failures stay
visible until resolved, history can be paused and failed imports retried."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from test_sync import TZ, _drain, _setup, client, google  # noqa: F401

from getmatics.db import system_session
from getmatics.integrations.google_ads.gateway import GoogleAdsApiError
from getmatics.sync import dates, status
from getmatics.sync.reports import DAILY_REPORTS

NOW = datetime(2026, 12, 10, 12, tzinfo=UTC)
TODAY = dates.account_today(TZ, NOW)
TARGET = dates.daily_start(TODAY, 6)
SEARCH = {"SEARCH"}
SEARCH_REPORTS = [r.name for r in DAILY_REPORTS if r.applies_to(SEARCH)]


def _cov(first, last=TODAY, synced=NOW - timedelta(hours=2), reports=SEARCH_REPORTS):
    return {r: {"first_date": first, "last_date": last, "last_synced_at": synced} for r in reports}


def _job(report="campaign_daily", kind="backfill", st="failed", frm=None, to=None, age_h=1):
    created = NOW - timedelta(hours=age_h)
    return status.Job(
        id=uuid.uuid4(),
        report=report,
        kind=kind,
        status=st,
        date_from=frm or TARGET,
        date_to=to or TARGET + timedelta(days=30),
        created_at=created,
        finished_at=created + timedelta(minutes=1) if st in ("failed", "done") else None,
        last_error="HTTP 500" if st == "failed" else None,
    )


def _st(coverage, jobs=(), **kw):
    args = dict(
        history_months=6,
        history_paused=False,
        time_zone=TZ,
        accessible=True,
        connection="connected",
        channels=SEARCH,
        coverage=coverage,
        jobs=list(jobs),
        now=NOW,
    )
    args.update(kw)
    return status.account_status(**args)


def test_up_to_date_only_with_complete_history():
    s = _st(_cov(TARGET))
    assert s["state"] == "up_to_date"
    assert s["recent"]["state"] == "current" and s["history"]["state"] == "complete"
    # Products don't apply to a Search-only account and don't block completeness.
    products = next(r for r in s["reports"] if r["report"] == "product_daily")
    assert products["state"] == "not_applicable"


def test_recent_current_but_history_incomplete_is_partial_not_up_to_date():
    s = _st(_cov(TODAY - timedelta(days=29)))
    assert s["recent"]["state"] == "current"
    assert s["history"]["state"] == "incomplete" and s["state"] == "partial"
    assert s["progress"] < 100
    s = _st(_cov(TODAY - timedelta(days=29)), [_job(st="queued")])
    assert s["history"]["state"] == "importing" and s["state"] == "importing"


def test_one_report_short_of_history_keeps_it_incomplete():
    cov = _cov(TARGET)
    cov["keyword_daily"]["first_date"] = TARGET + timedelta(days=60)
    s = _st(cov)
    assert s["history"]["state"] == "incomplete"
    assert s["history"]["complete_reports"] == len(SEARCH_REPORTS) - 1


def test_failed_history_stays_until_retried_or_covered():
    cov = _cov(TODAY - timedelta(days=29))
    failed = _job(age_h=3)
    s = _st(cov, [failed])
    assert s["state"] == "attention" and s["history"]["state"] == "failed"
    assert [f["id"] for f in s["failed_jobs"]] == [failed.id]
    retry = _job(st="queued", age_h=1)  # same report and dates, newer
    assert _st(cov, [failed, retry])["failed_jobs"] == []
    covered = _cov(TARGET - timedelta(days=1))
    assert _st(covered, [failed])["failed_jobs"] == []
    old = _job(age_h=24 * 40)
    assert _st(cov, [old])["failed_jobs"] == []  # older than 30 days


def test_failed_recent_clears_after_a_later_successful_sync():
    failed = _job(kind="recent", frm=TODAY - timedelta(days=2), to=TODAY, age_h=5)
    s = _st(_cov(TARGET, synced=NOW - timedelta(hours=6)), [failed])
    assert s["recent"]["state"] == "failed" and s["state"] == "attention"
    s = _st(_cov(TARGET, synced=NOW - timedelta(hours=1)), [failed])
    assert s["recent"]["state"] == "current" and s["state"] == "up_to_date"


def test_behind_blocked_waiting_and_paused():
    stale = _cov(TARGET, last=TODAY - timedelta(days=4), synced=NOW - timedelta(days=4))
    assert _st(stale)["recent"]["state"] == "behind" and _st(stale)["state"] == "partial"
    s = _st(_cov(TARGET), connection="needs_reconnect")
    assert s["recent"]["state"] == "blocked" and "Reconnect" in s["recent"]["detail"]
    assert s["state"] == "attention"
    assert _st(_cov(TARGET), accessible=False)["recent"]["state"] == "blocked"
    s = _st({}, [_job(kind="recent", st="queued")])
    assert s["state"] == "waiting" and s["history"]["state"] == "waiting"
    s = _st(_cov(TODAY - timedelta(days=29)), history_paused=True)
    assert s["history"]["state"] == "paused" and s["state"] == "partial"


def test_summary_worst_account_wins():
    assert status.summarize([{"state": "up_to_date"}, {"state": "partial"}])["state"] == "partial"
    s = status.summarize([{"state": "importing"}, {"state": "attention"}])
    assert s["state"] == "attention" and s["importing"] is True
    assert status.summarize([])["state"] == "none"


# --- API ------------------------------------------------------------------------


async def test_api_states_retry_and_pause(client, google):  # noqa: F811
    google.fail_from["keyword_view"] = GoogleAdsApiError(
        "Google Ads API error (HTTP 400: PROHIBITED_SEGMENT_WITH_METRIC_IN_SELECT)",
        ["PROHIBITED_SEGMENT_WITH_METRIC_IN_SELECT"],
        400,
    )
    ws_id, account_id = await _setup(client, google, history_months=2)
    await _drain(google)
    body = (await client.get(f"/api/workspaces/{ws_id}/sync")).json()
    a = body["accounts"][0]
    assert body["summary"]["state"] == "attention" and a["state"] == "attention"
    kw = [f for f in a["failed_jobs"] if f["report"] == "keyword_daily"]
    assert kw and a["failed"] == len(a["failed_jobs"])

    # Retry after Google recovers: the import succeeds and the failure clears.
    del google.fail_from["keyword_view"]
    for f in a["failed_jobs"]:
        r = await client.post(f"/api/workspaces/{ws_id}/sync/jobs/{f['id']}/retry")
        assert r.status_code == 200
    await _drain(google)
    a = (await client.get(f"/api/workspaces/{ws_id}/sync")).json()["accounts"][0]
    assert a["failed_jobs"] == [] and a["state"] == "up_to_date"
    assert a["history"]["state"] == "complete" and a["recent"]["state"] == "current"
    missing = uuid.uuid4()
    r = await client.post(f"/api/workspaces/{ws_id}/sync/jobs/{missing}/retry")
    assert r.status_code == 404

    # Ask for more history, then pause: queued history jobs are cancelled and the
    # planner queues none while paused; resume queues the next chunk again.
    async with system_session() as s:
        await s.execute(
            text("UPDATE ad_accounts SET history_months = 12 WHERE id = :a"), {"a": account_id}
        )
    cid = a["customer_id"]
    r = await client.post(
        f"/api/workspaces/{ws_id}/sync/history", json={"account": cid, "paused": True}
    )
    a = r.json()["accounts"][0]
    assert a["history"]["state"] == "paused" and a["history"]["paused"]
    from getmatics.sync import planner

    await planner.plan("weekly", workspace_id=uuid.UUID(ws_id))
    async with system_session() as s:
        open_history = await s.scalar(
            text(
                "SELECT count(*) FROM sync_jobs WHERE ad_account_id = :a"
                " AND kind IN ('backfill', 'monthly') AND status = 'queued'"
            ),
            {"a": account_id},
        )
    assert open_history == 0
    r = await client.post(
        f"/api/workspaces/{ws_id}/sync/history", json={"account": cid, "paused": False}
    )
    a = r.json()["accounts"][0]
    assert a["history"]["state"] == "importing" and a["state"] == "importing"
    async with system_session() as s:
        actions = (
            await s.scalars(
                text("SELECT action FROM audit_events WHERE workspace_id = :w"),
                {"w": uuid.UUID(ws_id)},
            )
        ).all()
    assert {"sync.retried", "sync.history_paused", "sync.history_resumed"} <= set(actions)
