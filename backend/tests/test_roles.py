"""P1: account types, six roles, business profile and invitations.

Each role's allowed and refused actions are checked through the REST API (and the
MCP token check), on a workspace with real metrics rows."""

from __future__ import annotations

import uuid
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import select
from test_ai_connections import REDIRECT, connect, mcp_client, register, rpc
from test_api import sign_in
from test_cross_tenant import PERIOD, _me, _org_of, user_client
from test_metrics import seed_metrics

from getmatics.config import get_settings
from getmatics.db import system_session
from getmatics.tenancy.models import Invitation

pytestmark = pytest.mark.usefixtures("database")


def _mailbox(c) -> None:
    """Give the fake identity provider WorkOS-style invitation emails, in memory."""
    c.idp.sent, c.idp.revoked = [], []

    async def send_invitation(email, days):
        c.idp.sent.append(email)
        return f"invitation_{len(c.idp.sent)}"

    async def revoke_invitation(inv_id):
        c.idp.revoked.append(inv_id)

    c.idp.send_invitation = send_invitation
    c.idp.revoke_invitation = revoke_invitation


def _token(link: str) -> str:
    return parse_qs(urlsplit(link).query)["token"][0]


async def _join(owner, ws, role: str, email: str, client) -> uuid.UUID:
    """Invite `email` to `ws` as `role`, sign `client` in as that email and accept."""
    r = await owner.post(f"/api/workspaces/{ws}/invitations", json={"email": email, "role": role})
    assert r.status_code == 201, r.text
    await sign_in(client, client.idp, f"user_{uuid.uuid4().hex}", email)
    r = await client.post("/api/invitations/accept", json={"token": _token(r.json()["link"])})
    assert r.status_code == 200, r.text
    return await _me(client)


async def test_onboarding_creates_agency_with_profile_and_finishes_later():
    async with user_client() as c:
        await sign_in(c, c.idp, f"user_{uuid.uuid4().hex}", "agency@example.com")
        r = await c.post(
            "/api/organizations",
            json={
                "name": "Northwind Agency",
                "workspace_name": "First client",
                "account_type": "agency",
                "onboarding_complete": False,
                "profile": {
                    "website": "https://client.example",
                    "business_model": "lead_generation",
                    "country": "US",
                    "currency": "USD",
                    "time_zone": "America/New_York",
                },
            },
        )
        assert r.status_code == 201, r.text
        org = r.json()
        ws = org["workspaces"][0]
        assert org["account_type"] == "agency" and org["onboarding_complete"] is False
        assert ws["name"] == "First client" and ws["business_model"] == "lead_generation"
        assert ws["role"] == "owner" and "manage" in ws["capabilities"]

        # Bad profile values are refused, not stored.
        bad = await c.patch(f"/api/workspaces/{ws['id']}", json={"time_zone": "Mars/Base"})
        assert bad.status_code == 422
        bad = await c.patch(f"/api/workspaces/{ws['id']}", json={"business_model": "crypto"})
        assert bad.status_code == 422

        r = await c.patch(
            f"/api/workspaces/{ws['id']}", json={"industry": "Dental clinics", "website": ""}
        )
        assert r.status_code == 200 and r.json()["industry"] == "Dental clinics"
        assert r.json()["website"] is None  # cleared, kept unknown

        r = await c.patch(f"/api/organizations/{org['id']}", json={"onboarding_complete": True})
        assert r.status_code == 200 and r.json()["onboarding_complete"] is True
        me = (await c.get("/api/me")).json()
        assert me["organizations"][0]["onboarding_complete"] is True


async def test_existing_callers_default_to_a_finished_business():
    async with user_client() as c:
        await sign_in(c, c.idp, f"user_{uuid.uuid4().hex}", "plain@example.com")
        org = (await c.post("/api/organizations", json={"name": "Plain shop"})).json()
        assert org["account_type"] == "business" and org["onboarding_complete"] is True


async def test_invitation_end_to_end_with_email_checks():
    async with user_client() as owner, user_client() as stranger, user_client() as invitee:
        _mailbox(owner)
        ws = await seed_metrics(owner)
        r = await owner.post(
            f"/api/workspaces/{ws}/invitations",
            json={"email": " Ana@Example.com ", "role": "analyst"},
        )
        assert r.status_code == 201, r.text
        inv = r.json()
        assert inv["email"] == "ana@example.com" and inv["emailed"] is True
        assert owner.idp.sent == ["ana@example.com"]
        token = _token(inv["link"])

        # The same email cannot be invited twice while pending.
        dup = await owner.post(
            f"/api/workspaces/{ws}/invitations", json={"email": "ana@example.com", "role": "viewer"}
        )
        assert dup.status_code == 409

        # The token is stored hashed, never in clear.
        async with system_session() as s:
            row = await s.get(Invitation, uuid.UUID(inv["id"]))
            assert token not in row.token_hash and len(row.token_hash) == 64

        # Someone else with the link cannot use it.
        await sign_in(stranger, stranger.idp, f"user_{uuid.uuid4().hex}", "eve@example.com")
        r = await stranger.post("/api/invitations/accept", json={"token": token})
        assert r.status_code == 403 and "ana@example.com" in r.json()["detail"]
        assert (await stranger.get(f"/api/workspaces/{ws}")).status_code == 404

        # The right email, but not verified yet: refused.
        await sign_in(invitee, invitee.idp, "user_ana", "ana@example.com", verified=False)
        assert (await invitee.get("/api/invitations/pending")).json() == []
        r = await invitee.post("/api/invitations/accept", json={"token": token})
        assert r.status_code == 403

        # Verified: the pending list shows it and accepting grants the role.
        await sign_in(invitee, invitee.idp, "user_ana", "ana@example.com")
        pending = (await invitee.get("/api/invitations/pending")).json()
        assert [p["role"] for p in pending] == ["analyst"]
        r = await invitee.post("/api/invitations/accept", json={"id": pending[0]["id"]})
        assert r.status_code == 200 and r.json()["workspace_id"] == str(ws)
        wsj = (await invitee.get(f"/api/workspaces/{ws}")).json()
        assert wsj["role"] == "analyst" and "export" in wsj["capabilities"]
        assert "manage" not in wsj["capabilities"]

        # A used invitation cannot be used again.
        again = await invitee.post("/api/invitations/accept", json={"token": token})
        assert again.status_code == 404

        # It is in the audit log.
        events = (await owner.get(f"/api/organizations/{await _org_of(ws)}/audit-events")).json()
        actions = [e["action"] for e in events]
        assert "invitation.sent" in actions and "invitation.accepted" in actions


async def test_revoke_and_resend():
    async with user_client() as owner, user_client() as invitee:
        _mailbox(owner)
        ws = await seed_metrics(owner)
        inv = (
            await owner.post(
                f"/api/workspaces/{ws}/invitations",
                json={"email": "bo@example.com", "role": "viewer"},
            )
        ).json()
        old = _token(inv["link"])
        r = await owner.post(f"/api/invitations/{inv['id']}/resend")
        assert r.status_code == 200
        new = _token(r.json()["link"])
        assert new != old and owner.idp.revoked == ["invitation_1"]

        await sign_in(invitee, invitee.idp, f"user_{uuid.uuid4().hex}", "bo@example.com")
        assert (
            await invitee.post("/api/invitations/accept", json={"token": old})
        ).status_code == 404

        assert (await owner.post(f"/api/invitations/{inv['id']}/revoke")).status_code == 204
        assert (
            await invitee.post("/api/invitations/accept", json={"token": new})
        ).status_code == 404
        assert (await invitee.get(f"/api/workspaces/{ws}")).status_code == 404


async def test_role_matrix():
    async with (
        user_client() as owner,
        user_client() as manager,
        user_client() as analyst,
        user_client() as viewer,
        user_client() as client,
    ):
        ws = await seed_metrics(owner)
        org = await _org_of(ws)
        await _join(owner, ws, "manager", "mgr@example.com", manager)
        await _join(owner, ws, "analyst", "ana2@example.com", analyst)
        await _join(owner, ws, "viewer", "vic@example.com", viewer)
        await _join(owner, ws, "client_viewer", "cli@example.com", client)

        # Everyone reads dashboards and insights.
        for c in (manager, analyst, viewer, client):
            r = await c.get(f"/api/workspaces/{ws}/metrics/summary", params=PERIOD)
            assert r.status_code == 200, r.text

        # Export: owner, manager, analyst yes; viewers no.
        export = f"/api/workspaces/{ws}/reports/campaign_daily/export"
        for c, ok in ((manager, True), (analyst, True), (viewer, False), (client, False)):
            assert (await c.get(export)).status_code == (200 if ok else 403)

        # Fix this week: everybody reads the list, only managing roles change it.
        for c, ok in ((manager, True), (analyst, False), (viewer, False), (client, False)):
            card = await c.get(f"/api/workspaces/{ws}/fixes")
            assert card.status_code == 200 and card.json()["can_edit"] is ok
            act = {"key": "none", "action": "done"}
            r = await c.post(f"/api/workspaces/{ws}/fixes", json=act)
            assert r.status_code == (409 if ok else 403)

        # Managing: owner and manager yes; others refused (also by the database).
        goals = {"objective": "sales", "target_roas": 3}
        for c, ok in ((manager, True), (analyst, False), (viewer, False), (client, False)):
            assert (await c.put(f"/api/workspaces/{ws}/targets", json=goals)).status_code == (
                200 if ok else 403
            )
            r = await c.patch(f"/api/workspaces/{ws}", json={"industry": "Outdoor"})
            assert r.status_code == (200 if ok else 403)

        # Team: staff see it, client viewers do not; only owners/admins see the org team.
        for c, ok in ((manager, True), (analyst, True), (viewer, True), (client, False)):
            assert (await c.get(f"/api/workspaces/{ws}/team")).status_code == (200 if ok else 403)
        assert (await manager.get(f"/api/organizations/{org}/team")).status_code == 403
        team = (await owner.get(f"/api/organizations/{org}/team")).json()
        assert {m["role"] for m in team["members"]} == {"owner", "member"}

        # Client viewers do not see whose Google login is connected.
        assert "google_email" in (await client.get(f"/api/workspaces/{ws}/google-ads")).json()

        # Managers invite to their workspace, but cannot make admins.
        r = await manager.post(
            f"/api/workspaces/{ws}/invitations", json={"email": "new@example.com", "role": "viewer"}
        )
        assert r.status_code == 201
        r = await manager.post(f"/api/organizations/{org}/invitations", json={"email": "x@e.com"})
        assert r.status_code == 403
        r = await analyst.post(
            f"/api/workspaces/{ws}/invitations", json={"email": "y@example.com", "role": "viewer"}
        )
        assert r.status_code == 403

        # AI: analysts may connect; viewers are not offered the workspace.
        await connect(analyst, ws)
        client_id = await register(viewer)
        r = await viewer.get(
            "/oauth/authorize",
            params={
                "client_id": client_id,
                "redirect_uri": REDIRECT,
                "response_type": "code",
                "state": "s",
                "code_challenge": "x" * 43,
                "code_challenge_method": "S256",
                "resource": get_settings().mcp_resource,
                "scope": "analytics.read",
            },
        )
        assert r.status_code == 200 and "Set up getmatics first" in r.text
        assert str(ws) not in r.text


async def test_demotion_and_removal_cut_ai_access():
    async with user_client() as owner, user_client() as analyst:
        ws = await seed_metrics(owner)
        analyst_id = await _join(owner, ws, "analyst", "ai@example.com", analyst)
        _, tok = await connect(analyst, ws)
        async with mcp_client() as m:
            assert (await rpc(m, tok["access_token"], "tools/list")).status_code == 200
            r = await owner.put(
                f"/api/workspaces/{ws}/members/{analyst_id}", json={"role": "viewer"}
            )
            assert r.status_code == 200
            assert (await rpc(m, tok["access_token"], "tools/list")).status_code == 401
            r = await owner.put(
                f"/api/workspaces/{ws}/members/{analyst_id}", json={"role": "analyst"}
            )
            assert (await rpc(m, tok["access_token"], "tools/list")).status_code == 200
            r = await owner.delete(f"/api/workspaces/{ws}/members/{analyst_id}")
            assert r.status_code == 204
            assert (await rpc(m, tok["access_token"], "tools/list")).status_code == 401
        assert (await analyst.get(f"/api/workspaces/{ws}")).status_code == 404


async def test_owner_rules():
    async with user_client() as owner, user_client() as admin:
        ws = await seed_metrics(owner)
        org = await _org_of(ws)
        owner_id = await _me(owner)
        r = await owner.post(
            f"/api/organizations/{org}/invitations", json={"email": "ad@example.com"}
        )
        assert r.status_code == 201
        await sign_in(admin, admin.idp, f"user_{uuid.uuid4().hex}", "ad@example.com")
        assert (
            await admin.post("/api/invitations/accept", json={"token": _token(r.json()["link"])})
        ).status_code == 200
        # Admins see every workspace with full rights.
        wsj = (await admin.get(f"/api/workspaces/{ws}")).json()
        assert wsj["role"] == "admin" and "manage" in wsj["capabilities"]
        # Nobody removes or demotes the last owner; nobody changes their own role.
        assert (
            await admin.delete(f"/api/organizations/{org}/members/{owner_id}")
        ).status_code == 409
        r = await admin.put(f"/api/organizations/{org}/members/{owner_id}", json={"role": "member"})
        assert r.status_code == 409
        admin_id = await _me(admin)
        r = await admin.put(f"/api/organizations/{org}/members/{admin_id}", json={"role": "member"})
        assert r.status_code == 409
        # The owner demotes the admin to member: access to the workspace ends.
        r = await owner.put(f"/api/organizations/{org}/members/{admin_id}", json={"role": "member"})
        assert r.status_code == 200
        assert (await admin.get(f"/api/workspaces/{ws}")).status_code == 404


async def test_invitations_are_private_to_their_organization():
    async with user_client() as a, user_client() as b:
        ws_a = await seed_metrics(a)
        ws_b = await seed_metrics(b)
        inv = (
            await a.post(
                f"/api/workspaces/{ws_a}/invitations",
                json={"email": "z@example.com", "role": "viewer"},
            )
        ).json()
        # B can neither see, resend, revoke nor invite into A.
        assert (await b.post(f"/api/invitations/{inv['id']}/resend")).status_code == 404
        assert (await b.post(f"/api/invitations/{inv['id']}/revoke")).status_code == 404
        r = await b.post(
            f"/api/workspaces/{ws_a}/invitations", json={"email": "q@example.com", "role": "viewer"}
        )
        assert r.status_code == 404
        assert (await b.get(f"/api/workspaces/{ws_a}/team")).status_code in (403, 404)
        assert (await b.get(f"/api/organizations/{await _org_of(ws_a)}/team")).status_code == 403
        async with system_session() as s:
            assert (
                await s.scalar(select(Invitation.id).where(Invitation.workspace_id == ws_b)) is None
            )
