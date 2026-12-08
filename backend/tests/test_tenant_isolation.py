"""Two seeded organizations must never see each other's data, even when a query
forgets to filter: Postgres Row Level Security is the last line of defence."""

import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from getmatics.db import identity_session, system_session, tenant_session
from getmatics.seed import SEED
from getmatics.tenancy import service
from getmatics.tenancy.models import Organization, OrganizationMember, Workspace, WorkspaceMember

pytestmark = pytest.mark.usefixtures("database")

ALPHA, BRAVO = SEED
ALPHA_USER, BRAVO_USER = ALPHA["user_id"], BRAVO["user_id"]


async def test_unfiltered_queries_only_return_own_rows():
    async with tenant_session(ALPHA_USER) as s:
        orgs = (await s.scalars(select(Organization))).all()
        workspaces = (await s.scalars(select(Workspace))).all()
        org_members = (await s.scalars(select(OrganizationMember))).all()
        ws_members = (await s.scalars(select(WorkspaceMember))).all()
    assert {o.id for o in orgs} == {ALPHA["org_id"]}
    assert {w.organization_id for w in workspaces} == {ALPHA["org_id"]}
    assert {m.user_id for m in org_members} == {ALPHA_USER}
    assert {m.user_id for m in ws_members} == {ALPHA_USER}


async def test_raw_sql_is_filtered_too():
    async with tenant_session(BRAVO_USER) as s:
        names = (await s.execute(text("SELECT name FROM workspaces"))).scalars().all()
    assert names == ["Bravo main"]


async def test_no_identity_sees_no_tenant_rows():
    async with identity_session() as s:
        assert (await s.scalars(select(Workspace))).all() == []
        assert (await s.scalars(select(Organization))).all() == []


async def test_system_session_sees_everything():
    async with system_session() as s:
        org_ids = set((await s.scalars(select(Organization.id))).all())
    assert {ALPHA["org_id"], BRAVO["org_id"]} <= org_ids


async def test_cannot_read_other_tenants_workspace_by_id():
    bravo_ws = BRAVO["workspaces"][0][0]
    async with tenant_session(ALPHA_USER) as s:
        with pytest.raises(service.NotFound):
            await service.get_workspace(s, bravo_ws)


async def test_cannot_create_workspace_in_other_org_via_service():
    async with tenant_session(ALPHA_USER) as s:
        with pytest.raises(service.NotFound):
            await service.create_workspace(s, ALPHA_USER, BRAVO["org_id"], "sneaky")


async def test_database_blocks_direct_insert_into_other_org():
    with pytest.raises(DBAPIError, match="row-level security"):
        async with tenant_session(ALPHA_USER) as s:
            s.add(
                Workspace(
                    id=uuid.uuid4(),
                    organization_id=BRAVO["org_id"],
                    name="x",
                    created_by=ALPHA_USER,
                )
            )
            await s.flush()


async def test_database_blocks_joining_other_org():
    with pytest.raises(DBAPIError, match="row-level security"):
        async with tenant_session(ALPHA_USER) as s:
            s.add(
                OrganizationMember(
                    organization_id=BRAVO["org_id"], user_id=ALPHA_USER, role="owner"
                )
            )
            await s.flush()


async def test_update_and_delete_of_other_tenant_affect_nothing():
    async with tenant_session(ALPHA_USER) as s:
        updated = await s.execute(text("UPDATE workspaces SET name = 'pwned'"))
        assert updated.rowcount == len(ALPHA["workspaces"])
        await s.rollback()
    async with tenant_session(ALPHA_USER) as s:
        deleted = await s.execute(
            text("DELETE FROM organizations WHERE id = :id"), {"id": BRAVO["org_id"]}
        )
        assert deleted.rowcount == 0
    async with system_session() as s:
        assert await s.get(Organization, BRAVO["org_id"]) is not None


async def test_new_user_creates_org_and_workspace():
    async with identity_session() as s:
        user = await service.upsert_user(
            s,
            service.IdentityProfile(
                workos_user_id=f"user_{uuid.uuid4().hex}", email="c@example.com"
            ),
        )
    async with tenant_session(user.id) as s:
        org, ws = await service.create_organization(s, user.id, "Charlie Co")
        extra = await service.create_workspace(s, user.id, org.id, "Second")
    async with tenant_session(user.id) as s:
        orgs = await service.list_organizations(s, user.id)
    assert [o.name for o in orgs] == ["Charlie Co"]
    assert {w.id for w in orgs[0].workspaces} == {ws.id, extra.id}
    async with tenant_session(ALPHA_USER) as s:
        assert (await s.get(Workspace, ws.id)) is None
