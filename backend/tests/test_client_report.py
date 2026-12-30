"""Branded monthly client reports: calendar periods, figures that are missing rather than
zero, wording, who may open and edit, branding, and tenant isolation."""

from __future__ import annotations

import base64
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import text, update
from test_cross_tenant import _org_of, user_client
from test_metrics import seed_metrics
from test_roles import _join, _mailbox

from getmatics.db import system_session
from getmatics.integrations.models import AdAccount, Integration, IntegrationStatus
from getmatics.metrics import client_report, service

PNG = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 40).decode()


@pytest.fixture
def today(monkeypatch):
    monkeypatch.setattr(client_report, "_today", lambda: date(2026, 11, 20))


def test_periods_follow_calendar_months():
    p = client_report.periods(date(2026, 10, 1), date(2026, 11, 20))
    assert (p["start"], p["end"]) == (date(2026, 10, 1), date(2026, 10, 31))
    assert (p["previous_start"], p["previous_end"]) == (date(2026, 9, 1), date(2026, 9, 30))
    assert p["complete"]
    # A running month is compared with the same days of the month before.
    p = client_report.periods(date(2026, 11, 1), date(2026, 11, 20))
    assert not p["complete"]
    assert (p["end"], p["previous_end"]) == (date(2026, 11, 19), date(2026, 10, 19))
    # ... which may be shorter.
    p = client_report.periods(date(2026, 3, 1), date(2026, 3, 31))
    assert p["previous_end"] == date(2026, 2, 28)
    # On the 1st the month before has just been completed; the new one has no day yet.
    assert client_report.periods(date(2026, 10, 1), date(2026, 11, 1))["complete"]
    for month in (date(2026, 11, 1), date(2027, 1, 1), date(2023, 1, 1)):
        with pytest.raises(service.BadRequest):
            client_report.periods(month, date(2026, 11, 1))
    for bad in ("2026-13", "2026-1", "nope", "2026-11-01"):
        with pytest.raises(service.BadRequest):
            client_report.month_start(bad)


def _fig(value, change=None):
    return {"value": value, "previous": None, "change_pct": change}


def test_highlights_wording():
    ads = {
        "currency": "USD",
        "totals": {"cost": _fig(2000.0, 5.2)},
        "platforms": [
            {
                "name": name,
                "currency": "USD",
                "figures": {"conversions": _fig(80.0, -12.0), "cost_per_conversion": _fig(12.5)},
            }
            for name in ("Google Ads", "Meta Ads")
        ],
        "campaigns": [
            {"name": "Brand", "conversions": 50.0},
            {"name": "Reels", "conversions": 9.0},
        ],
    }
    store = {
        "currency": "USD",
        "figures": {
            "net_sales": _fig(8400.0, 0.4),
            "orders": _fig(1.0),
            "total_roas": _fig(4.2),
        },
        "products": [{"name": "Boots", "net_sales": 900.0}],
    }
    lines = client_report.highlights({"sales": [store], "ads": ads, "website": None}, "October")
    assert lines[0] == "Net sales were $8,400 from 1 order, about the same as October."
    assert "Ad spend was $2,000, up 5% on October. Net sales were 4.2 times ad spend." in lines
    assert any("conversions were down 12% on October" in x for x in lines)
    # Two platforms count conversions their own way: never ranked against each other.
    assert not any("most conversions" in x for x in lines)
    ads["platforms"].pop()
    lines = client_report.highlights({"sales": [], "ads": ads, "website": None}, "October")
    assert any("Brand brought the most conversions (50)" in x for x in lines)
    assert not any("sales" in x.lower() for x in lines)  # conversions are not sales
    assert client_report.highlights({"sales": [], "ads": None, "website": None}, "October") == []
    # Rounded half up, like the browser rounds the same figures next to this text.
    visits = {"sessions": _fig(1200.0, -2.5)}
    site = {"name": "Shop - GA4", "figures": visits, "channels": []}
    web = {"analytics": [site], "search": []}
    lines = client_report.highlights({"sales": [], "ads": None, "website": web}, "October")
    assert lines == ["The website had 1,200 visits, down 3% on October."]
    assert [client_report._num(v) for v in (1208.5, 9, 9.25)] == ["1,209", "9", "9.3"]


async def _get(c, ws, month="2026-09"):
    return await c.get(f"/api/workspaces/{ws}/client-report", params={"month": month})


@pytest.mark.usefixtures("database")
async def test_ads_report_currencies_and_missing_months(today):
    async with user_client() as c:
        ws = await seed_metrics(c)
        body = (await _get(c, ws)).json()
        # USD and EUR accounts: no total, one row each.
        assert body["ads"]["totals"] is None and body["ads"]["daily"] is None
        assert {r["name"] for r in body["ads"]["platforms"]} == {
            "Google Ads (USD)",
            "Google Ads (EUR)",
        }
        assert any("different currencies" in x for x in body["checks"])
        assert body["sales"] == [] and body["website"] is None

        async with system_session() as s:
            await s.execute(
                update(AdAccount)
                .where(AdAccount.workspace_id == ws, AdAccount.currency_code == "EUR")
                .values(selected=False)
            )
        body = (await _get(c, ws)).json()
        ads = body["ads"]
        assert body["complete"] and ads["currency"] == "USD"
        summary = (
            await c.get(
                f"/api/workspaces/{ws}/metrics/summary",
                params={"start": "2026-09-01", "end": "2026-09-30"},
            )
        ).json()
        assert ads["totals"]["cost"]["value"] == summary["totals"]["cost"]["current"]
        assert sum(d["cost"] for d in ads["daily"]) == pytest.approx(ads["totals"]["cost"]["value"])
        assert ads["campaigns"][0]["cost"] >= ads["campaigns"][-1]["cost"]
        # August was never imported: no change is claimed, and the preparer is told why.
        assert ads["totals"]["cost"]["change_pct"] is None
        assert ads["totals"]["cost"]["previous"] is None
        assert any("not fully imported for ads" in x for x in body["checks"])
        # A month without ads has no advertising section instead of zeros.
        july = (await _get(c, ws, "2026-07")).json()
        assert july["ads"] is None and july["highlights"] == []

        assert (await _get(c, ws, "2026-12")).status_code == 422
        assert (await _get(c, ws, "soon")).status_code == 422


async def _add_store(ws: uuid.UUID, history_from: date) -> None:
    org, integ, store = await _org_of(ws), uuid.uuid4(), uuid.uuid4()
    async with system_session() as s:
        s.add(
            Integration(
                id=integ,
                organization_id=org,
                provider="shopify",
                status=IntegrationStatus.CONNECTED,
            )
        )
        await s.flush()
        await s.execute(
            text(
                "INSERT INTO shopify_stores (id, organization_id, workspace_id, integration_id,"
                " shop_domain, client_id, name, currency_code, time_zone, history_done,"
                " history_from)"
                " VALUES (:id, :o, :ws, :i, :d, 'app', 'Shop', 'USD', 'UTC', true, :h)"
            ),
            {
                "id": store,
                "o": org,
                "ws": ws,
                "i": integ,
                "d": f"{store.hex}.myshopify.com",
                "h": history_from,
            },
        )
        # $100 on each of the 31 days of August, $200 on each of the 30 days of September.
        for i in range(61):
            d = date(2026, 8, 1) + timedelta(days=i)
            await s.execute(
                text(
                    "INSERT INTO shop_orders (workspace_id, store_id, order_id, created_at,"
                    " processed_at, updated_at, order_date, subtotal)"
                    " VALUES (:w, :s, :n, :t, :t, :t, :d, :v)"
                ),
                {
                    "w": ws,
                    "s": store,
                    "n": i + 1,
                    "t": datetime(d.year, d.month, d.day, 12, tzinfo=UTC),
                    "d": d,
                    "v": 100 if d.month == 8 else 200,
                },
            )


@pytest.mark.usefixtures("database")
async def test_sales_compare_calendar_months(today):
    async with user_client() as c:
        ws = await seed_metrics(c)
        await _add_store(ws, date(2026, 8, 1))
        store = (await _get(c, ws)).json()["sales"][0]
        net = store["figures"]["net_sales"]
        # All 31 days of August, not the 30 days before September.
        assert (net["value"], net["previous"]) == (6000.0, 3100.0)
        assert net["change_pct"] == pytest.approx(93.5)
        assert len(store["daily"]) == 30
        async with system_session() as s:
            await s.execute(
                text("UPDATE shopify_stores SET history_from = '2026-08-15' WHERE workspace_id=:w"),
                {"w": ws},
            )
        body = (await _get(c, ws)).json()
        assert body["sales"][0]["figures"]["net_sales"]["change_pct"] is None
        assert any("not fully imported for the store" in x for x in body["checks"])


@pytest.mark.usefixtures("database")
async def test_branding_notes_and_roles(today):
    async with (
        user_client() as owner,
        user_client() as manager,
        user_client() as analyst,
        user_client() as client,
    ):
        _mailbox(owner)
        ws = await seed_metrics(owner)
        brand = f"/api/organizations/{await _org_of(ws)}/report-branding"
        notes = f"/api/workspaces/{ws}/client-report/notes"
        await _join(owner, ws, "manager", "rm@example.com", manager)
        await _join(owner, ws, "analyst", "ra@example.com", analyst)
        await _join(owner, ws, "client_viewer", "rc@example.com", client)

        empty = (await owner.get(brand)).json()
        assert empty["is_set"] is False and empty["default_name"] == "Metrics shop"
        body = {"name": " Bright Ads ", "logo": PNG, "color": "#1A7F5A", "contact": ""}
        r = await owner.put(brand, json=body)
        assert r.status_code == 200, r.text
        assert r.json()["name"] == "Bright Ads" and r.json()["contact"] is None
        for bad in (
            {"logo": "data:image/svg+xml;base64,PHN2Zy8+"},
            {"logo": "https://example.com/logo.png"},
            {"logo": "data:image/png;base64," + base64.b64encode(b"<script>").decode()},
            {
                "logo": "data:image/png;base64,"
                + base64.b64encode(b"\x89PNG\r\n\x1a\n" * 40000).decode()
            },
            {"color": "red;}"},
        ):
            assert (await owner.put(brand, json=bad)).status_code == 422, bad
        assert (await manager.put(brand, json=body)).status_code == 403

        # A manager sees the agency's branding and writes the text; an analyst only opens it.
        r = await manager.put(notes, json={"month": "2026-09", "summary": "Good month.\n"})
        assert r.status_code == 200 and r.json()["summary"] == "Good month."
        assert (await analyst.put(notes, json={"month": "2026-09"})).status_code == 403
        seen = (await _get(analyst, ws)).json()
        assert seen["branding"]["color"] == "#1a7f5a" and seen["branding"]["logo"] == PNG
        assert seen["notes"]["summary"] == "Good month."
        assert (seen["can_edit"], seen["can_brand"]) == (False, False)
        # Drafts stay with the agency until it sends the report.
        assert (await _get(client, ws)).status_code == 403
        assert (await client.put(notes, json={"month": "2026-09"})).status_code == 403
        # Notes belong to one month; empty text returns to the automatic summary.
        assert (await _get(owner, ws, "2026-08")).json()["notes"]["summary"] is None
        r = await owner.put(notes, json={"month": "2026-09", "summary": "  "})
        assert r.json()["summary"] is None


@pytest.mark.usefixtures("database")
async def test_other_organizations_get_nothing(today):
    async with user_client() as owner, user_client() as stranger:
        ws = await seed_metrics(owner)
        org = await _org_of(ws)
        await owner.put(f"/api/organizations/{org}/report-branding", json={"name": "Mine"})
        await seed_metrics(stranger)
        assert (await _get(stranger, ws)).status_code == 404
        notes = f"/api/workspaces/{ws}/client-report/notes"
        assert (await stranger.put(notes, json={"month": "2026-09"})).status_code == 404
        brand = f"/api/organizations/{org}/report-branding"
        assert (await stranger.get(brand)).status_code == 404
        assert (await stranger.put(brand, json={"name": "Theirs"})).status_code == 404
        assert (await owner.get(brand)).json()["name"] == "Mine"
