"""Tenancy operations. Callers pass a tenant session, so Postgres policies apply."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.tenancy.models import (
    Organization,
    OrganizationMember,
    Role,
    User,
    Workspace,
    WorkspaceMember,
)


class NotFound(Exception):
    pass


class Forbidden(Exception):
    pass


@dataclass(frozen=True)
class IdentityProfile:
    """What the identity provider tells us about a signed-in user."""

    workos_user_id: str
    email: str
    first_name: str | None = None
    last_name: str | None = None


async def upsert_user(session: AsyncSession, profile: IdentityProfile) -> User:
    user = await session.scalar(select(User).where(User.workos_user_id == profile.workos_user_id))
    now = datetime.now(UTC)
    if user is None:
        user = User(workos_user_id=profile.workos_user_id, email=profile.email)
        session.add(user)
    user.email = profile.email
    user.first_name = profile.first_name
    user.last_name = profile.last_name
    user.last_login_at = now
    await session.flush()
    return user


async def get_user(session: AsyncSession, user_id: uuid.UUID) -> User | None:
    return await session.get(User, user_id)


async def create_organization(
    session: AsyncSession, user_id: uuid.UUID, name: str, first_workspace_name: str | None = None
) -> tuple[Organization, Workspace]:
    """Create a business with the caller as owner, plus its first workspace."""
    org = Organization(id=uuid.uuid4(), name=name, created_by=user_id)
    session.add(org)
    await session.flush()
    session.add(OrganizationMember(organization_id=org.id, user_id=user_id, role=Role.OWNER))
    await session.flush()
    workspace = await create_workspace(session, user_id, org.id, first_workspace_name or name)
    return org, workspace


async def create_workspace(
    session: AsyncSession, user_id: uuid.UUID, organization_id: uuid.UUID, name: str
) -> Workspace:
    role = await session.scalar(
        select(OrganizationMember.role).where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.user_id == user_id,
        )
    )
    if role is None:
        raise NotFound("organization")
    if role not in (Role.OWNER, Role.ADMIN):
        raise Forbidden("Only owners and admins can create workspaces")
    workspace = Workspace(
        id=uuid.uuid4(), organization_id=organization_id, name=name, created_by=user_id
    )
    session.add(workspace)
    await session.flush()
    session.add(WorkspaceMember(workspace_id=workspace.id, user_id=user_id, role=role))
    await session.flush()
    return workspace


@dataclass(frozen=True)
class OrganizationView:
    id: uuid.UUID
    name: str
    role: Role
    workspaces: list[Workspace]


async def list_organizations(session: AsyncSession, user_id: uuid.UUID) -> list[OrganizationView]:
    """Organizations the user belongs to, each with the workspaces they can see.

    No tenant filter is written here on purpose beyond the membership join:
    Row Level Security limits the rows to what this user may see.
    """
    rows = (
        await session.execute(
            select(Organization, OrganizationMember.role)
            .join(OrganizationMember, OrganizationMember.organization_id == Organization.id)
            .where(OrganizationMember.user_id == user_id)
            .order_by(Organization.created_at, Organization.name)
        )
    ).all()
    workspaces = (
        await session.scalars(select(Workspace).order_by(Workspace.created_at, Workspace.name))
    ).all()
    by_org: dict[uuid.UUID, list[Workspace]] = {}
    for ws in workspaces:
        by_org.setdefault(ws.organization_id, []).append(ws)
    return [
        OrganizationView(id=org.id, name=org.name, role=role, workspaces=by_org.get(org.id, []))
        for org, role in rows
    ]


async def get_workspace(session: AsyncSession, workspace_id: uuid.UUID) -> Workspace:
    workspace = await session.get(Workspace, workspace_id)
    if workspace is None:
        raise NotFound("workspace")
    return workspace
