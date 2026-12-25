"""Meta Ads: Facebook Login for Business, ad account discovery (business portfolios
too), selection, sync into the shared ad tables, conversion events, the platform
filter and breakdown, with a fake Meta in place of the real one."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from sqlalchemy import func, select, text
from test_api import FakeIdP, sign_in

from getmatics.app_service.main import create_app
from getmatics.config import get_settings
from getmatics.db import system_session
from getmatics.integrations.meta_ads import reports
from getmatics.integrations.meta_ads.gateway import (
    ADS_READ,
    BUSINESS_MANAGEMENT,
    MetaAccount,
    MetaAdsRest,
    MetaApiError,
    MetaGrant,
    MetaReconnectNeeded,
)
from getmatics.sync import tables as t
from getmatics.sync.worker import Worker

OWN, CLIENT = 101010101010101, 202020202020202


def _days(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def _metric_row(day: date, **extra):
    return {
        "date_start": day.isoformat(),
        "date_stop": day.isoformat(),
        "spend": "12.50",
        "impressions": "1000",
        "inline_link_clicks": "40",
        "actions": [
            {"action_type": "link_click", "value": "40"},
            {"action_type": "omni_purchase", "value": "2"},
            {"action_type": "offsite_conversion.fb_pixel_purchase", "value": "2"},
            {"action_type": "lead", "value": "1"},
            {"action_type": "omni_add_to_cart", "value": "5"},
        ],
        "action_values": [{"action_type": "omni_purchase", "value": "80.00"}],
        **extra,
    }


class FakeMeta:
    """Implements the MetaAdsGateway protocol in memory."""

    def __init__(self):
        self.request_count = 0
        # Each fake Meta has its own user: connections of one user affect each other.
        self.user_id = str(uuid.uuid4().int % 10**15)
        self.scopes = frozenset({ADS_READ, BUSINESS_MANAGEMENT})
        self.fail: Exception | None = None
        self.revoked: list[str] = []
        self.insight_calls: list[dict] = []

    def authorization_url(self, state: str) -> str:
        return f"https://www.facebook.com/dialog/oauth?state={state}&config_id=555"

    async def exchange_code(self, code: str) -> MetaGrant:
        return MetaGrant(
            access_token=f"token-{code}",
            expires_at=None,
            user_id=self.user_id,
            name="Ads Owner",
            scopes=self.scopes,
            token_type="SYSTEM_USER",
        )

    async def revoke(self, access_token: str) -> None:
        self.revoked.append(access_token)

    async def ad_accounts(self, access_token, scopes):
        self.request_count += 1
        if self.fail:
            raise self.fail
        return [
            MetaAccount(OWN, "My shop", "USD", "Asia/Karachi", "ENABLED", found_via={"user"}),
            MetaAccount(
                CLIENT,
                "Client store",
                "EUR",
                "Europe/Berlin",
                "ENABLED",
                business_id=777,
                business_name="Agency portfolio",
                found_via={"client"},
            ),
        ]

    async def get_all(self, access_token, path, params):
        self.request_count += 1
        if self.fail:
            raise self.fail
        edge = path.rsplit("/", 1)[-1]
        if edge == "campaigns":
            return [
                {
                    "id": "31",
                    "name": "Spring sale",
                    "status": "ACTIVE",
                    "objective": "OUTCOME_SALES",
                    "daily_budget": "2500",
                    "bid_strategy": "LOWEST_COST_WITHOUT_CAP",
                }
            ]
        if edge == "adsets":
            return [{"id": "41", "name": "Lookalike", "status": "ACTIVE", "campaign_id": "31"}]
        if edge == "ads":
            return [
                {
                    "id": "51",
                    "name": "Video ad",
                    "status": "PAUSED",
                    "adset_id": "41",
                    "campaign_id": "31",
                    "creative": {"title": "Shoes on sale", "link_url": "https://shop.example"},
                }
            ]
        return []

    async def insights(self, access_token, account_id, params, since, until):
        self.request_count += 1
        self.insight_calls.append({**params, "since": since, "until": until})
        if self.fail:
            raise self.fail
        rows = []
        ids = {"campaign_id": "31", "adset_id": "41", "ad_id": "51"}
        for d in _days(since, until):
            if params.get("breakdowns") == "publisher_platform":
                rows.append(_metric_row(d, **ids, publisher_platform="facebook"))
                rows.append(_metric_row(d, **ids, publisher_platform="instagram"))
            elif params.get("breakdowns") == "country":
                rows.append(_metric_row(d, **ids, country="PK"))
            elif params.get("breakdowns") == "device_platform":
                rows.append(_metric_row(d, **ids, device_platform="mobile_app"))
            else:
                rows.append(_metric_row(d, **ids))
        return rows


@pytest.fixture
def meta():
    return FakeMeta()


@pytest.fixture
async def client(meta):
    idp = FakeIdP()
    app = create_app(identity_provider=idp, meta_ads=meta)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as c:
        c.idp = idp
        yield c


async def _new_workspace(client) -> str:
    await sign_in(client, client.idp, f"user_{uuid.uuid4().hex}", "owner@example.com")
    org = (await client.post("/api/organizations", json={"name": "Shop"})).json()
    return org["workspaces"][0]["id"]


async def _connect(client, ws_id):
    r = await client.get("/integrations/meta-ads/connect", params={"workspace_id": ws_id})
    assert r.status_code == 302, r.text
    assert "config_id=555" in r.headers["location"]
    nonce = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    return await client.get(
        "/integrations/meta-ads/callback", params={"code": "c1", "state": nonce}
    )


async def _drain(meta) -> None:
    worker = Worker(google_ads_gateway(), meta)
    for _ in range(50):
        stats = await worker.run(max_seconds=60)
        if stats.done == 0 and stats.failed == 0 and stats.retried == 0:
            return
    raise AssertionError("queue did not drain")


def google_ads_gateway():
    from test_google_ads import FakeGoogle

    return FakeGoogle()


async def _setup(client, meta, months=1) -> tuple[str, uuid.UUID]:
    ws_id = await _new_workspace(client)
    r = await _connect(client, ws_id)
    assert r.headers["location"] == f"/app/workspace/?id={ws_id}&meta_ads=connected"
    r = await client.put(
        f"/api/workspaces/{ws_id}/meta-ads/accounts",
        json={"accounts": [{"customer_id": str(OWN), "selected": True, "history_months": months}]},
    )
    assert r.status_code == 200, r.text
    async with system_session() as s:
        account_id = await s.scalar(
            text("SELECT id FROM ad_accounts WHERE workspace_id = :w AND customer_id = :c"),
            {"w": ws_id, "c": OWN},
        )
    return ws_id, account_id


# --- connection ---------------------------------------------------------------------


@pytest.mark.usefixtures("database")
async def test_connect_lists_accounts_and_portfolios(client, meta):
    ws_id = await _new_workspace(client)
    status = (await client.get(f"/api/workspaces/{ws_id}/meta-ads")).json()
    assert status["status"] == "not_connected" and status["platform"] == "meta_ads"
    assert status["configured"] and status["max_history_months"] == 37
    assert {o["key"] for o in status["conversion_event_options"] if o["default"]} == {
        "purchase",
        "lead",
    }

    r = await _connect(client, ws_id)
    assert r.status_code == 302
    conn = (await client.get(f"/api/workspaces/{ws_id}/meta-ads")).json()
    assert conn["status"] == "connected"
    assert conn["logins"][0]["google_email"] == f"Ads Owner ({meta.user_id})"
    accounts = {a["customer_id"]: a for a in conn["accounts"]}
    assert set(accounts) == {str(OWN), str(CLIENT)}
    assert accounts[str(CLIENT)]["business_name"] == "Agency portfolio"
    assert accounts[str(OWN)]["selectable"]

    # Google Ads stays separate: no Meta accounts there.
    google = (await client.get(f"/api/workspaces/{ws_id}/google-ads")).json()
    assert google["accounts"] == []

    # Reconnecting the same Meta login updates it instead of adding another.
    await _connect(client, ws_id)
    conn = (await client.get(f"/api/workspaces/{ws_id}/meta-ads")).json()
    assert len(conn["logins"]) == 1

    # Too much history for Meta is refused.
    r = await client.put(
        f"/api/workspaces/{ws_id}/meta-ads/accounts",
        json={"accounts": [{"customer_id": str(OWN), "selected": True, "history_months": 48}]},
    )
    assert r.status_code == 422


@pytest.mark.usefixtures("database")
async def test_without_ads_read_nothing_is_kept(client, meta):
    meta.scopes = frozenset({"public_profile"})
    ws_id = await _new_workspace(client)
    r = await _connect(client, ws_id)
    assert r.headers["location"].endswith("meta_ads_error=scope")
    assert meta.revoked == ["token-c1"]
    conn = (await client.get(f"/api/workspaces/{ws_id}/meta-ads")).json()
    assert conn["status"] == "not_connected"


# --- sync -----------------------------------------------------------------------------


@pytest.mark.usefixtures("database")
async def test_sync_into_shared_tables(client, meta):
    ws_id, account_id = await _setup(client, meta, months=1)
    await _drain(meta)

    async with system_session() as s:
        camp = (
            await s.execute(select(t.campaigns).where(t.campaigns.c.ad_account_id == account_id))
        ).one()
        assert camp.name == "Spring sale" and camp.channel_type == "META"
        assert camp.budget_amount_micros == 25_000_000  # 2500 cents = 25.00 USD
        day = (
            await s.execute(
                select(t.campaign_daily)
                .where(t.campaign_daily.c.ad_account_id == account_id)
                .limit(1)
            )
        ).one()
        assert day.cost_micros == 12_500_000 and day.clicks == 40
        assert day.conversions == Decimal(3)  # 2 purchases (omni, not twice) + 1 lead
        assert day.conversions_value == Decimal(80)
        assert day.all_conversions == Decimal(8)  # + 5 adds to cart
        platforms = set(
            (
                await s.scalars(
                    select(t.campaign_segment_daily.c.segment_value)
                    .where(
                        t.campaign_segment_daily.c.ad_account_id == account_id,
                        t.campaign_segment_daily.c.segment_type == "platform",
                    )
                    .distinct()
                )
            ).all()
        )
        assert platforms == {"facebook", "instagram"}
        country = await s.scalar(
            select(t.campaign_segment_daily.c.segment_value).where(
                t.campaign_segment_daily.c.ad_account_id == account_id,
                t.campaign_segment_daily.c.segment_type == "country",
            )
        )
        assert country == "2586"  # Pakistan, as a Google-style country id
        events = dict(
            (
                await s.execute(
                    select(
                        t.conversion_action_daily.c.conversion_action_id,
                        func.sum(t.conversion_action_daily.c.all_conversions),
                    )
                    .where(t.conversion_action_daily.c.ad_account_id == account_id)
                    .group_by(t.conversion_action_daily.c.conversion_action_id)
                )
            ).all()
        )
        assert set(events) == {
            reports.event_id("purchase"),
            reports.event_id("lead"),
            reports.event_id("add_to_cart"),
        }
        reports_done = set(
            (
                await s.scalars(
                    select(t.data_coverage.c.report).where(
                        t.data_coverage.c.ad_account_id == account_id
                    )
                )
            ).all()
        )
    assert {"campaign_daily", "ad_daily", "platform_daily"} <= reports_done
    assert "keyword_daily" not in reports_done  # Google-only reports are not asked for
    assert all(c["level"] in ("campaign", "adset", "ad") for c in meta.insight_calls)

    yesterday = date.today() - timedelta(days=1)
    start = (yesterday - timedelta(days=6)).isoformat()
    base = f"/api/workspaces/{ws_id}/metrics"
    summary = (
        await client.get(f"{base}/summary", params={"start": start, "end": yesterday.isoformat()})
    ).json()
    assert summary["accounts"][0]["platform"] == "meta_ads"
    assert float(summary["totals"]["cost"]["current"]) == pytest.approx(12.5 * 7)

    split = (
        await client.get(
            f"{base}/breakdown/platform", params={"start": start, "end": yesterday.isoformat()}
        )
    ).json()
    assert {r["placement"] for r in split["results"]} == {"Facebook", "Instagram"}

    only_google = (
        await client.get(f"{base}/summary", params={"start": start, "platform": "google_ads"})
    ).json()
    assert only_google["accounts"] == []

    ad_sets = (
        await client.get(f"{base}/rank/ad_groups", params={"start": start, "platform": "meta"})
    ).json()
    assert ad_sets["results"][0]["ad_group"] == "Lookalike"

    # Keywords are Google-only: a Meta account is not reported as missing data.
    kws = (await client.get(f"{base}/rank/keywords", params={"start": start})).json()
    assert not any("no data has been imported" in w for w in kws["warnings"])

    # Insights work on Meta-only data and name Meta, not Google.
    ins = await client.get(f"{base}/insights", params={"start": start})
    assert ins.status_code == 200, ins.text
    questions = {q["id"]: q for q in ins.json()["questions"]}
    assert questions["wasting_campaigns"]["status"] != "unavailable"
    assert questions["converting_keywords"]["status"] == "unavailable"
    assert questions["google_vs_meta"]["missing"] == ["google_ads"]
    assert "Google reports" not in json.dumps(ins.json())

    # Goals list only the events this account uses (or counts).
    outcomes = (await client.get(f"/api/workspaces/{ws_id}/conversion-outcomes")).json()
    names = {a["name"] for a in outcomes["actions"]}
    assert names == {"Purchases", "Leads", "Adds to cart"}
    purchase = next(a for a in outcomes["actions"] if a["name"] == "Purchases")
    assert purchase["outcome"] == "purchase" and purchase["counted_in_conversions"]

    # Import status uses Meta's reports and shows the account id as Meta does.
    sync = (await client.get(f"/api/workspaces/{ws_id}/sync")).json()
    row = sync["accounts"][0]
    assert row["platform"] == "meta_ads" and row["customer_id"] == str(OWN)
    titles = {r["report"] for r in row["reports"]}
    assert "platform_daily" in titles and "keyword_daily" not in titles
    assert row["history"]["state"] == "complete", row["history"]

    # CSV export: Meta account ids stay plain digits.
    csv = await client.get(f"/api/workspaces/{ws_id}/reports/campaign_daily/export")
    assert csv.status_code == 200 and f",{OWN}," in csv.text


@pytest.mark.usefixtures("database")
async def test_changing_conversion_events_reimports(client, meta):
    ws_id, account_id = await _setup(client, meta, months=1)
    await _drain(meta)
    r = await client.put(
        f"/api/workspaces/{ws_id}/meta-ads/accounts/{OWN}/conversion-events",
        json={"events": ["add_to_cart"]},
    )
    assert r.status_code == 200, r.text
    account = next(a for a in r.json()["accounts"] if a["customer_id"] == str(OWN))
    assert account["conversion_events"] == ["add_to_cart"]
    await _drain(meta)
    async with system_session() as s:
        conv = await s.scalar(
            select(t.campaign_daily.c.conversions)
            .where(t.campaign_daily.c.ad_account_id == account_id)
            .order_by(t.campaign_daily.c.date.desc())
            .limit(1)
        )
    assert conv == Decimal(5)

    r = await client.put(
        f"/api/workspaces/{ws_id}/meta-ads/accounts/{OWN}/conversion-events",
        json={"events": ["not_an_event"]},
    )
    assert r.status_code == 422


@pytest.mark.usefixtures("database")
async def test_expired_token_needs_reconnect(client, meta):
    ws_id, account_id = await _setup(client, meta)
    meta.fail = MetaReconnectNeeded("Meta no longer accepts this connection.")
    await _drain(meta)
    conn = (await client.get(f"/api/workspaces/{ws_id}/meta-ads")).json()
    assert conn["status"] == "needs_reconnect"


@pytest.mark.usefixtures("database")
async def test_rate_limit_waits_without_failing(client, meta):
    ws_id, account_id = await _setup(client, meta)
    meta.fail = MetaApiError("limit", 17, None, 400, retry_after_minutes=12)
    stats = await Worker(google_ads_gateway(), meta).run(max_seconds=30, max_jobs=1)
    assert stats.retried == 1 and stats.failed == 0
    async with system_session() as s:
        job = (
            await s.execute(
                select(t.sync_jobs).where(
                    t.sync_jobs.c.ad_account_id == account_id, t.sync_jobs.c.last_error == "limit"
                )
            )
        ).one()
    assert job.status == "queued" and job.attempts == 0
    assert job.run_after > datetime.now(UTC) + timedelta(minutes=10)


@pytest.mark.usefixtures("database")
async def test_disconnect_stops_import(client, meta):
    ws_id, _ = await _setup(client, meta)
    conn = (await client.get(f"/api/workspaces/{ws_id}/meta-ads")).json()
    login = conn["logins"][0]["id"]
    r = await client.delete(f"/api/workspaces/{ws_id}/meta-ads/logins/{login}")
    assert r.status_code == 200
    assert r.json()["status"] == "disconnected"
    assert meta.revoked == ["token-c1"]


# --- gateway ------------------------------------------------------------------------


def _rest(handler) -> MetaAdsRest:
    return MetaAdsRest(
        get_settings(), http=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )


async def test_gateway_exchanges_for_long_lived_user_token():
    soon = int((datetime.now(UTC) + timedelta(hours=2)).timestamp())
    later = int((datetime.now(UTC) + timedelta(days=60)).timestamp())
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        q = dict(request.url.params)
        seen.append(request.url.path)
        if request.url.path.endswith("/oauth/access_token"):
            if q.get("grant_type") == "fb_exchange_token":
                return httpx.Response(200, json={"access_token": "long"})
            return httpx.Response(200, json={"access_token": "short"})
        if request.url.path.endswith("/debug_token"):
            exp = soon if q["input_token"] == "short" else later
            return httpx.Response(
                200,
                json={
                    "data": {
                        "is_valid": True,
                        "type": "USER",
                        "expires_at": exp,
                        "scopes": ["ads_read", "public_profile"],
                    }
                },
            )
        if request.url.path.endswith("/me"):
            assert q["appsecret_proof"]
            return httpx.Response(200, json={"id": "42", "name": "Pat"})
        return httpx.Response(404)

    grant = await _rest(handler).exchange_code("code")
    assert grant.access_token == "long" and grant.label == "Pat (42)"
    assert grant.expires_at is not None and grant.expires_at.timestamp() == later
    assert ADS_READ in grant.scopes


async def test_gateway_reads_permissions_when_debug_token_lists_none():
    """Facebook Login for Business tokens can come back from debug_token without
    scopes; me/permissions then says what was granted."""

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/oauth/access_token"):
            return httpx.Response(200, json={"access_token": "tok"})
        if path.endswith("/debug_token"):
            return httpx.Response(200, json={"data": {"is_valid": True, "type": "USER"}})
        if path.endswith("/me/permissions"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"permission": "ads_read", "status": "granted"},
                        {"permission": "business_management", "status": "declined"},
                    ]
                },
            )
        if path.endswith("/me"):
            return httpx.Response(200, json={"id": "42", "name": "Pat"})
        return httpx.Response(404)

    grant = await _rest(handler).exchange_code("code")
    assert ADS_READ in grant.scopes and "business_management" not in grant.scopes


async def test_gateway_keeps_first_token_when_exchange_drops_ads_read():
    soon = int((datetime.now(UTC) + timedelta(hours=2)).timestamp())
    later = int((datetime.now(UTC) + timedelta(days=60)).timestamp())

    def handler(request: httpx.Request) -> httpx.Response:
        q = dict(request.url.params)
        path = request.url.path
        if path.endswith("/oauth/access_token"):
            long = q.get("grant_type") == "fb_exchange_token"
            return httpx.Response(200, json={"access_token": "long" if long else "short"})
        if path.endswith("/debug_token"):
            short = q["input_token"] == "short"
            data = {
                "is_valid": True,
                "type": "USER",
                "expires_at": soon if short else later,
                "scopes": ["ads_read", "public_profile"] if short else ["public_profile"],
            }
            return httpx.Response(200, json={"data": data})
        if path.endswith("/me"):
            return httpx.Response(200, json={"id": "42", "name": "Pat"})
        return httpx.Response(404)

    grant = await _rest(handler).exchange_code("code")
    assert grant.access_token == "short" and ADS_READ in grant.scopes


async def test_gateway_splits_requests_meta_finds_too_big():
    def handler(request: httpx.Request) -> httpx.Response:
        rng = json.loads(request.url.params["time_range"])
        if rng["since"] != rng["until"]:
            return httpx.Response(
                400,
                json={
                    "error": {
                        "code": 1,
                        "error_subcode": 1487534,
                        "message": "Please reduce the amount of data you're asking for",
                    }
                },
            )
        return httpx.Response(200, json={"data": [{"date_start": rng["since"]}]})

    rows = await _rest(handler).insights(
        "tok", OWN, {"level": "campaign"}, date(2026, 12, 1), date(2026, 12, 4)
    )
    assert [r["date_start"] for r in rows] == [
        "2026-12-01",
        "2026-12-02",
        "2026-12-03",
        "2026-12-04",
    ]


async def test_gateway_error_kinds_and_paging():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/me/adaccounts"):
            calls["n"] += 1
            if "after" not in request.url.params:
                return httpx.Response(
                    200,
                    json={
                        "data": [{"account_id": "1", "name": "A", "account_status": 1}],
                        "paging": {"next": str(request.url.copy_add_param("after", "x"))},
                    },
                )
            return httpx.Response(200, json={"data": [{"account_id": "2", "name": "B"}]})
        if path.endswith("/me/businesses"):
            return httpx.Response(
                400, json={"error": {"code": 200, "message": "Requires business_management"}}
            )
        if path.endswith("/act_9/insights"):
            return httpx.Response(400, json={"error": {"code": 190, "message": "expired"}})
        if path.endswith("/act_8/insights"):
            return httpx.Response(
                400,
                json={"error": {"code": 80000, "message": "too many calls"}},
                headers={
                    "x-business-use-case-usage": json.dumps(
                        {"8": [{"type": "ads_insights", "estimated_time_to_regain_access": 7}]}
                    )
                },
            )
        return httpx.Response(404)

    rest = _rest(handler)
    found = await rest.ad_accounts("tok", frozenset({ADS_READ, BUSINESS_MANAGEMENT}))
    assert [a.account_id for a in found] == [1, 2] and calls["n"] == 2
    assert found[0].status == "ENABLED"
    with pytest.raises(MetaReconnectNeeded):
        await rest.insights("tok", 9, {}, date(2026, 12, 1), date(2026, 12, 1))
    with pytest.raises(MetaApiError) as exc:
        await rest.insights("tok", 8, {}, date(2026, 12, 1), date(2026, 12, 1))
    assert exc.value.rate_limited and exc.value.retry_after_minutes == 7


def test_event_counting_prefers_aggregated_types():
    row = _metric_row(date(2026, 12, 1))
    values = reports.event_values(row)
    assert values["purchase"] == (Decimal(2), Decimal(80))
    assert reports.counted_events(None) == ("purchase", "lead")
    assert reports.counted_events(["bogus"]) == ("purchase", "lead")
    assert reports.budget_micros("1500", "JPY") == 1_500_000_000
    assert reports.budget_micros("1500", "USD") == 15_000_000


@pytest.mark.usefixtures("database")
async def test_google_and_meta_together():
    from test_google_ads import CLIENT_A
    from test_google_ads import _connect as connect_google
    from test_sync import FakeAds

    google, meta = FakeAds(), FakeMeta()
    idp = FakeIdP()
    app = create_app(identity_provider=idp, google_ads=google, meta_ads=meta)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        client.idp = idp
        ws_id = await _new_workspace(client)
        await connect_google(client, google, ws_id)
        r = await client.put(
            f"/api/workspaces/{ws_id}/google-ads/accounts",
            json={
                "accounts": [{"customer_id": str(CLIENT_A), "selected": True, "history_months": 1}]
            },
        )
        assert r.status_code == 200, r.text
        await _connect(client, ws_id)
        r = await client.put(
            f"/api/workspaces/{ws_id}/meta-ads/accounts",
            json={"accounts": [{"customer_id": str(OWN), "selected": True, "history_months": 1}]},
        )
        assert r.status_code == 200, r.text
        worker = Worker(google, meta)
        for _ in range(50):
            stats = await worker.run(max_seconds=60)
            if stats.done == 0 and stats.failed == 0 and stats.retried == 0:
                break

        start = (date.today() - timedelta(days=7)).isoformat()
        base = f"/api/workspaces/{ws_id}/metrics"
        summary = (await client.get(f"{base}/summary", params={"start": start})).json()
        assert {a["platform"] for a in summary["accounts"]} == {"google_ads", "meta_ads"}
        assert any("one sale can be counted by both" in w for w in summary["warnings"])
        meta_only = (
            await client.get(f"{base}/summary", params={"start": start, "platform": "meta_ads"})
        ).json()
        assert [a["platform"] for a in meta_only["accounts"]] == ["meta_ads"]
        assert not any("counted by both" in w for w in meta_only["warnings"])

        ins = (await client.get(f"{base}/insights", params={"start": start})).json()
        q = next(q for q in ins["questions"] if q["id"] == "google_vs_meta")
        assert q["status"] == "answered", q
        assert "Google Ads:" in q["answer"] and "Meta Ads:" in q["answer"]

        # One platform picked: its own figures only, without the workspace-wide goals
        # and budget, and the other platform's login state doesn't show up.
        r = await client.put(
            f"/api/workspaces/{ws_id}/targets",
            json={"objective": "sales", "currency": "USD", "monthly_budget": 0.01},
        )
        assert r.status_code == 200, r.text
        async with system_session() as s:
            await s.execute(
                text(
                    "UPDATE integrations SET status = 'needs_reconnect' WHERE provider = 'meta_ads'"
                )
            )
        costs = {}
        for platform in ("", "google_ads", "meta_ads"):
            params = {"start": start, **({"platform": platform} if platform else {})}
            one = (await client.get(f"{base}/insights", params=params)).json()
            assert one["platform"] == (platform or None)
            costs[platform] = one["headline"]["cost"]
            ids = {a["id"] for a in one["alerts"]}
            assert ("budget_pace" in ids) == (platform == "")
            assert ("sync_failed" in ids) == (platform != "google_ads")
        assert costs["google_ads"] > 0 and costs["meta_ads"] > 0
        assert costs[""] == pytest.approx(costs["google_ads"] + costs["meta_ads"])

        # Placement split covers the Meta account only; hours the Google one only.
        split = (await client.get(f"{base}/breakdown/platform", params={"start": start})).json()
        assert {r["platform"] for r in split["results"]} == {"meta_ads"}
        hours = (await client.get(f"{base}/breakdown/hour", params={"start": start})).json()
        assert {r["platform"] for r in hours["results"]} == {"google_ads"}


# --- in-app questions (Gemini) --------------------------------------------------------


@pytest.mark.usefixtures("database")
async def test_meta_data_never_goes_to_gemini(client, meta, monkeypatch):
    from getmatics import ask

    ws_id, _ = await _setup(client, meta, months=1)
    await _drain(meta)
    yesterday = date.today() - timedelta(days=1)
    url = f"/api/workspaces/{ws_id}/ask"
    body = {
        "question": "How are my campaigns doing?",
        "start": (yesterday - timedelta(days=6)).isoformat(),
        "end": yesterday.isoformat(),
    }
    sent: list[str] = []

    async def fake(question, data, http=None):
        sent.append(json.dumps(data, default=str))
        return "From AI."

    monkeypatch.setenv("GEMINI_API_KEY", "k-test")
    monkeypatch.setattr(ask, "gemini", fake)
    get_settings.cache_clear()
    ask._usage.clear()
    try:
        out = (await client.post(url, json=body)).json()
        assert out["source"] == "ai" and ask.META_LEFT_OUT in out["notes"]
        blob = sent[0]
        assert "Spring sale" not in blob and "meta_ads" not in blob
        assert '"google_ads": null' in blob  # no ad totals: the only account is Meta's
        # A question about Meta is not sent at all.
        out = (await client.post(url, json={**body, "question": "How is Instagram doing?"})).json()
        assert len(sent) == 1 and out["source"] != "ai"
        assert ask.META_LEFT_OUT in out["notes"]
    finally:
        monkeypatch.delenv("GEMINI_API_KEY")
        get_settings.cache_clear()
        ask._usage.clear()
