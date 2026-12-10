"""Metric accuracy edge cases (P0-B): zero denominators, fractional conversions,
ratios of sums, and paused or removed campaigns still counted in totals."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from test_metrics import D0, D1, USD, _m, _scope, _user_id, client, data  # noqa: F401

from getmatics.db import system_session, tenant_session
from getmatics.metrics import service
from getmatics.metrics.dictionary import derive
from getmatics.sync import tables as t


def _raw(impr=0, clicks=0, cost_micros=0, conv="0", value="0"):
    return {
        "impressions": impr,
        "clicks": clicks,
        "cost_micros": cost_micros,
        "conversions": Decimal(conv),
        "conversions_value": Decimal(value),
    }


def test_zero_denominators_are_unavailable_not_zero():
    m = derive(_raw())
    for k in ("ctr", "avg_cpc", "cpm", "conversion_rate", "cost_per_conversion", "roas"):
        assert m[k] is None, k
    m = derive(_raw(impr=1000, clicks=0, cost_micros=2_000_000))
    assert m["ctr"] == Decimal("0") and m["cpm"] == Decimal("2.00")
    assert m["avg_cpc"] is None and m["conversion_rate"] is None
    assert m["cost_per_conversion"] is None  # spend without conversions: no CPA, not 0
    assert derive(_raw(conv="2", value="40"))["roas"] is None  # value without spend


def test_fractional_conversions_are_kept_and_summed_before_dividing():
    third = Decimal("0.333333")
    m = derive(_raw(clicks=3, cost_micros=30_000_000, conv=str(third * 3)))
    assert m["conversions"] == Decimal("1.00")
    # 30 / 0.999999, not 30 / 1
    assert m["cost_per_conversion"] == Decimal("30.00")
    m = derive(_raw(clicks=7, cost_micros=7_000_000, conv="0.5", value="12.5"))
    assert m["conversions"] == Decimal("0.50")
    assert m["conversion_rate"] == Decimal("0.0714")
    assert m["cost_per_conversion"] == Decimal("14.00")
    assert m["value_per_conversion"] == Decimal("25.00")


def test_overall_ctr_is_a_ratio_of_sums_not_an_average_of_ratios():
    a = _raw(impr=100, clicks=10)  # 10% CTR
    b = _raw(impr=1000, clicks=10)  # 1% CTR
    total = derive({k: a[k] + b[k] for k in a})
    assert total["ctr"] == Decimal("0.0182")  # 20 / 1100, not (10% + 1%) / 2 = 5.5%


@pytest.mark.usefixtures("database")
async def test_removed_campaign_spend_still_counts(client, data):  # noqa: F811
    """Google's account totals include paused and removed campaigns; so do ours."""
    user_id = await _user_id(client)
    scope = await _scope(data, user_id, accounts=["111-000-0011"])
    async with tenant_session(user_id) as s:
        before = (await service.account_summary(s, scope))["totals"]["cost"]
    async with system_session() as s:
        owner = {"workspace_id": data, "ad_account_id": scope.accounts[0].id}
        await s.execute(
            t.campaigns.insert().values(
                **owner, campaign_id=9, name="Old promo", status="REMOVED", channel_type="SEARCH"
            )
        )
        await s.execute(
            t.campaign_daily.insert().values(
                **owner, date=D0 + timedelta(days=2), campaign_id=9, **_m(50, 2, 7.25, 0.5, 5)
            )
        )
    async with tenant_session(user_id) as s:
        after = (await service.account_summary(s, scope))["totals"]["cost"]
        camps = await service.ranked(s, scope, "campaign", limit=50)
    assert after - before == Decimal("7.25")
    removed = next(c for c in camps["results"] if c["campaign_id"] == 9)
    assert removed["status"] == "REMOVED" and removed["conversions"] == Decimal("0.50")
    assert D1 >= D0
