"""Business goals: targets per goal type, conversion outcome mapping, month-to-date
progress, unavailable (never zero) lines, and insights that follow the goals."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from test_api import sign_in
from test_cross_tenant import user_client
from test_metrics import NO_IS, _m

from getmatics.db import system_session
from getmatics.integrations.models import AdAccount, Integration, IntegrationStatus
from getmatics.sync import tables as t

pytestmark = pytest.mark.usefixtures("database")

CID = 7770000077
ACCOUNT = "777-000-0077"
PURCHASE_ACTION, FORM_ACTION = 501, 502


def _month_days() -> list[date]:
    today = datetime.now(UTC).date()
    start = today.replace(day=1)
    end = max(start, today - timedelta(days=1))
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


async def _workspace(c) -> str:
    """One USD account: each day this month $10 spend, 20 clicks, 2 conversions
    (1 purchase worth $30, 1 form)."""
    await sign_in(c, c.idp, f"user_{uuid.uuid4().hex}", "goals@example.com")
    org = (await c.post("/api/organizations", json={"name": "Goals shop"})).json()
    ws, org_id = uuid.UUID(org["workspaces"][0]["id"]), uuid.UUID(org["id"])
    integ, acc = uuid.uuid4(), uuid.uuid4()
    async with system_session() as s:
        s.add(
            Integration(
                id=integ,
                organization_id=org_id,
                provider="google_ads",
                status=IntegrationStatus.CONNECTED,
                external_user_email=f"{uuid.uuid4().hex}@example.com",
            )
        )
        await s.flush()
        s.add(
            AdAccount(
                id=acc,
                organization_id=org_id,
                workspace_id=ws,
                integration_id=integ,
                customer_id=CID,
                login_customer_id=CID,
                name="Goals USD",
                currency_code="USD",
                time_zone="UTC",
                selected=True,
                history_months=6,
            )
        )
        await s.flush()
        own = {"workspace_id": ws, "ad_account_id": acc}
        await s.execute(
            t.conversion_actions.insert(),
            [
                {
                    **own,
                    "conversion_action_id": PURCHASE_ACTION,
                    "name": "Checkout",
                    "category": "PURCHASE",
                    "type": "WEBPAGE",
                    "status": "ENABLED",
                    "include_in_conversions_metric": True,
                },
                {
                    **own,
                    "conversion_action_id": FORM_ACTION,
                    "name": "Contact form",
                    "category": "SUBMIT_LEAD_FORM",
                    "type": "WEBPAGE",
                    "status": "ENABLED",
                    "include_in_conversions_metric": True,
                },
            ],
        )
        days = _month_days()
        await s.execute(
            t.campaign_daily.insert(),
            [
                {**own, "date": d, "campaign_id": 1, **_m(200, 20, 10.0, 2, 30), **NO_IS}
                for d in days
            ],
        )
        rows = []
        for d in days:
            for action, value in ((PURCHASE_ACTION, 30), (FORM_ACTION, 0)):
                rows.append(
                    {
                        **own,
                        "date": d,
                        "campaign_id": 1,
                        "conversion_action_id": action,
                        "conversions": Decimal(1),
                        "conversions_value": Decimal(value),
                        "all_conversions": Decimal(1),
                        "all_conversions_value": Decimal(value),
                    }
                )
        await s.execute(t.conversion_action_daily.insert(), rows)
    return str(ws)


def _lines(progress) -> dict:
    return {line["key"]: line for line in progress["lines"]}


async def test_money_targets_need_a_currency_and_round_trip():
    async with user_client() as c:
        ws = await _workspace(c)
        r = await c.put(f"/api/workspaces/{ws}/targets", json={"target_cpl": "20"})
        assert r.status_code == 422
        body = {
            "objective": "leads",
            "currency": "USD",
            "primary_outcome": "lead",
            "target_cpl": "20",
            "monthly_leads": 40,
            "growth_pct": "10",
            "monthly_revenue": "5000",
        }
        r = await c.put(f"/api/workspaces/{ws}/targets", json=body)
        assert r.status_code == 200, r.text
        out = r.json()
        assert out["primary_outcome"] == "lead" and out["monthly_leads"] == 40
        assert "lead" in out["primary_outcomes"]


async def test_leads_are_unavailable_until_mapped_then_counted():
    async with user_client() as c:
        ws = await _workspace(c)
        await c.put(
            f"/api/workspaces/{ws}/targets",
            json={
                "objective": "leads",
                "currency": "USD",
                "target_cpl": "12",
                "monthly_leads": 25,
                "monthly_revenue": "5000",
            },
        )
        lines = _lines((await c.get(f"/api/workspaces/{ws}/goals/progress")).json())
        assert lines["target_cpl"]["state"] == "unavailable"
        assert lines["monthly_leads"]["state"] == "unavailable"
        assert lines["monthly_leads"]["actual"] is None  # never zero
        assert "Shopify" in lines["monthly_revenue"]["reason"]

        # Suggestions from Google's category, not yet saved.
        acts = (await c.get(f"/api/workspaces/{ws}/conversion-outcomes")).json()
        by_id = {a["conversion_action_id"]: a for a in acts["actions"]}
        assert by_id[str(PURCHASE_ACTION)]["outcome"] == "purchase"
        assert by_id[str(FORM_ACTION)]["outcome"] == "form"
        assert not acts["mapped"] and acts["can_edit"]

        items = [
            {"account": ACCOUNT, "conversion_action_id": PURCHASE_ACTION, "outcome": "purchase"},
            {"account": ACCOUNT, "conversion_action_id": FORM_ACTION, "outcome": "form"},
        ]
        r = await c.put(f"/api/workspaces/{ws}/conversion-outcomes", json={"items": items})
        assert r.status_code == 200 and r.json()["mapped"]

        progress = (await c.get(f"/api/workspaces/{ws}/goals/progress")).json()
        lines = _lines(progress)
        days = len(_month_days())
        assert progress["leads"] == days  # one form a day; purchases are not leads
        assert lines["target_cpl"]["actual"] == pytest.approx(10.0)  # $10 / 1 lead
        assert lines["target_cpl"]["state"] == "on_track"
        assert lines["monthly_leads"]["projected"] == pytest.approx(
            days * progress["period"]["days_in_month"] / days
        )

        bad = [{"account": "123-123-1234", "conversion_action_id": 1, "outcome": "lead"}]
        r = await c.put(f"/api/workspaces/{ws}/conversion-outcomes", json={"items": bad})
        assert r.status_code == 422


async def test_currency_mismatch_and_off_track_goals_show_in_insights():
    async with user_client() as c:
        ws = await _workspace(c)
        await c.put(
            f"/api/workspaces/{ws}/targets",
            json={
                "objective": "sales",
                "currency": "EUR",
                "target_cpa": "4",
                "monthly_conversions": 100000,
                "target_roas": "2",
            },
        )
        lines = _lines((await c.get(f"/api/workspaces/{ws}/goals/progress")).json())
        assert lines["target_cpa"]["state"] == "unavailable"
        assert "EUR" in lines["target_cpa"]["reason"]
        assert lines["monthly_conversions"]["state"] == "off_track"
        assert lines["target_roas"]["state"] == "on_track"  # $30 value / $10 spend = 3x

        start = _month_days()[0].isoformat()
        end = _month_days()[-1].isoformat()
        ins = (
            await c.get(
                f"/api/workspaces/{ws}/metrics/insights", params={"start": start, "end": end}
            )
        ).json()
        ids = {a["id"] for a in ins.get("alerts", [])}
        assert "goal_monthly_conversions" in ids, ids


async def test_leads_goal_without_mapping_asks_to_map():
    async with user_client() as c:
        ws = await _workspace(c)
        await c.put(f"/api/workspaces/{ws}/targets", json={"objective": "leads"})
        days = _month_days()
        ins = (
            await c.get(
                f"/api/workspaces/{ws}/metrics/insights",
                params={"start": days[0].isoformat(), "end": days[-1].isoformat()},
            )
        ).json()
        assert "map_conversions" in {a["id"] for a in ins.get("alerts", [])}


async def test_other_organizations_cannot_read_or_map():
    async with user_client() as a, user_client() as b:
        ws = await _workspace(a)
        await sign_in(b, b.idp, f"user_{uuid.uuid4().hex}", "other@example.com")
        await b.post("/api/organizations", json={"name": "Other"})
        assert (await b.get(f"/api/workspaces/{ws}/goals/progress")).status_code == 404
        assert (await b.get(f"/api/workspaces/{ws}/conversion-outcomes")).status_code == 404
        items = [{"account": ACCOUNT, "conversion_action_id": FORM_ACTION, "outcome": "lead"}]
        r = await b.put(f"/api/workspaces/{ws}/conversion-outcomes", json={"items": items})
        assert r.status_code == 404
