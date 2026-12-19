"""Reconciliation (P0-B): imported data is compared with Google's live answer for
the same period, per report key and for the account total."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import update
from test_sync import FakeAds, _drain, _setup, client, google  # noqa: F401

from getmatics import reconcile
from getmatics.db import system_session
from getmatics.sync import dates
from getmatics.sync import tables as t

pytestmark = pytest.mark.usefixtures("database")

TZ = "America/New_York"


def _period(days: int) -> reconcile.Period:
    y = dates.account_today(TZ) - timedelta(days=1)
    return reconcile.Period(f"last_{days}", y - timedelta(days=days - 1), y)


def test_presets_end_yesterday_and_cover_whole_months():
    today = date(2026, 12, 10)
    assert reconcile.preset("last_7_days", today) == reconcile.Period(
        "last_7_days", date(2026, 12, 3), date(2026, 12, 9)
    )
    lm = reconcile.preset("last_month", today)
    assert (lm.start, lm.end) == (date(2026, 11, 1), date(2026, 11, 30))
    six = reconcile.preset("last_6_months", today)
    assert (six.start, six.end) == (date(2026, 6, 1), date(2026, 11, 30))


def test_compare_flags_missing_rows_and_labels_late_conversions():
    p = reconcile.Period("p", date(2026, 11, 1), date(2026, 11, 30))
    m = ["clicks", "conversions"]
    db = {(1,): {"clicks": Decimal(10), "conversions": Decimal("1.5")}}
    live = {
        (1,): {"clicks": Decimal(10), "conversions": Decimal("2.5")},
        (2,): {"clicks": Decimal(3), "conversions": Decimal(0)},
    }
    s, diffs = reconcile.compare(
        db,
        live,
        ["campaign_id"],
        m,
        account="A",
        period=p,
        report="r",
        late_possible=True,
        last_synced_at=datetime(2026, 12, 1, tzinfo=UTC),
    )
    assert (s.keys, s.matched, s.exact_mismatches, s.conversion_mismatches) == (2, 0, 1, 1)
    notes = {(d.key, d.metric): d.note for d in diffs}
    assert notes[("campaign_id=2", "clicks")] == "missing in database"
    assert notes[("campaign_id=1", "conversions")].startswith("possibly late conversions")


async def test_imported_data_matches_google_then_a_changed_row_is_caught(client, google):  # noqa: F811
    ws_id, account_id = await _setup(client, google, history_months=2)
    ws = uuid.UUID(ws_id)
    await _drain(google)

    result = await reconcile.run(google, [_period(7), _period(30)], workspace_id=ws)
    assert result.ok, [d.row() for d in result.differences]
    assert not result.differences
    reports = {s.report for s in result.summaries}
    assert {"account_total", "campaign_daily", "search_term_daily", "device_daily"} <= reports
    assert result.operations > 0

    # Corrupt one imported day: clicks no longer match, for that report and the total.
    day = _period(7).start
    async with system_session() as s:
        await s.execute(
            update(t.campaign_daily)
            .where(t.campaign_daily.c.ad_account_id == account_id, t.campaign_daily.c.date == day)
            .values(clicks=t.campaign_daily.c.clicks + 1)
        )
    result = await reconcile.run(google, [_period(7)], reports=[], workspace_id=ws)
    assert not result.ok
    total = next(s for s in result.summaries if s.report == "account_total")
    assert total.exact_mismatches == 1
    d = next(d for d in result.differences if d.metric == "clicks")
    assert (d.database - d.google) == 1 and d.note == "mismatch"


async def test_late_conversions_are_reported_not_failed(client, google):  # noqa: F811
    ws_id, _ = await _setup(client, google, history_months=1)
    ws = uuid.UUID(ws_id)
    await _drain(google)

    class LateGoogle(FakeAds):
        pass

    late = LateGoogle()
    late.__dict__.update(google.__dict__)
    original = late.search

    async def search(token, customer_id, login, query):
        rows = await original(token, customer_id, login, query)
        for r in rows:
            if "metrics" in r and "conversions" in r["metrics"]:
                r["metrics"] = {**r["metrics"], "conversions": r["metrics"]["conversions"] + 1}
        return rows

    late.search = search
    result = await reconcile.run(late, [_period(7)], reports=[], workspace_id=ws)
    assert result.ok  # impressions, clicks and cost still match
    total = next(s for s in result.summaries if s.report == "account_total")
    assert total.conversion_mismatches == 1
    assert result.differences[0].note.startswith("possibly late conversions")


def test_cli_summary_and_csv(tmp_path):
    p = reconcile.Period("p", date(2026, 11, 1), date(2026, 11, 30))
    res = reconcile.Result(
        summaries=[reconcile.Summary("Acme", "p", "campaign_daily", 2, 1, 1, 0)],
        differences=[
            reconcile.Difference(
                "Acme",
                p.label,
                "campaign_daily",
                "campaign_id=1",
                "clicks",
                Decimal(5),
                Decimal(4),
                "mismatch",
            )
        ],
        operations=3,
    )
    out = tmp_path / "d.csv"
    reconcile.write_csv(res, str(out))
    assert "campaign_id=1,clicks,5,4,1,mismatch" in out.read_text()
    import io

    buf = io.StringIO()
    reconcile.print_summary(res, buf)
    assert "some impressions, clicks or cost differ" in buf.getvalue()


async def test_account_selected_in_two_workspaces_is_flagged(client, google):  # noqa: F811
    from test_google_ads import CLIENT_A

    await _setup(client, google, history_months=1)
    await _setup(client, google, history_months=1)
    result = await reconcile.run(google, [_period(7)], reports=[], customer_id=CLIENT_A)
    assert any("is selected in" in w and "workspaces" in w for w in result.warnings)
    assert all("(" in s.account for s in result.summaries)  # workspace shown per line
