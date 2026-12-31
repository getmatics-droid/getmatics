"""Tenancy operations. Callers pass a tenant session, so Postgres policies apply."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.config import get_settings
from getmatics.tenancy.models import (
    ACCOUNT_TYPES,
    Organization,
    OrganizationMember,
    OrgRole,
    User,
    Workspace,
    WorkspaceMember,
    WorkspaceRole,
)

Role = OrgRole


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
    email_verified: bool = False


async def upsert_user(session: AsyncSession, profile: IdentityProfile) -> User:
    user = await session.scalar(select(User).where(User.workos_user_id == profile.workos_user_id))
    now = datetime.now(UTC)
    if user is None and profile.email_verified and get_settings().workos_relink_by_email:
        # Same person, new WorkOS user id (after moving from the WorkOS Staging to the
        # Production environment): keep their account by relinking it, but only when
        # WorkOS has verified the email and exactly one account has it. Switched on
        # only for the move (WORKOS_RELINK_BY_EMAIL), since then every id changes.
        matches = (
            await session.scalars(
                select(User).where(func.lower(User.email) == profile.email.strip().lower())
            )
        ).all()
        if len(matches) == 1:
            user = matches[0]
            user.workos_user_id = profile.workos_user_id
    if user is None:
        user = User(workos_user_id=profile.workos_user_id, email=profile.email)
        session.add(user)
    user.email = profile.email
    user.first_name = profile.first_name
    user.last_name = profile.last_name
    user.email_verified = profile.email_verified
    user.last_login_at = now
    await session.flush()
    return user


async def get_user(session: AsyncSession, user_id: uuid.UUID) -> User | None:
    return await session.get(User, user_id)


PROFILE_FIELDS = ("website", "industry", "business_model", "country", "currency", "time_zone")


async def create_organization(
    session: AsyncSession,
    user_id: uuid.UUID,
    name: str,
    first_workspace_name: str | None = None,
    account_type: str = "business",
    profile: dict | None = None,
    onboarded: bool = True,
) -> tuple[Organization, Workspace]:
    """Create an organization with the caller as owner, plus its first workspace
    (the business itself, or an agency's first client)."""
    if account_type not in ACCOUNT_TYPES:
        raise ValueError("account_type")
    org = Organization(
        id=uuid.uuid4(),
        name=name,
        created_by=user_id,
        account_type=account_type,
        onboarded_at=datetime.now(UTC) if onboarded else None,
    )
    session.add(org)
    await session.flush()
    session.add(OrganizationMember(organization_id=org.id, user_id=user_id, role=Role.OWNER))
    await session.flush()
    workspace = await create_workspace(
        session, user_id, org.id, first_workspace_name or name, profile=profile
    )
    return org, workspace


async def create_workspace(
    session: AsyncSession,
    user_id: uuid.UUID,
    organization_id: uuid.UUID,
    name: str,
    profile: dict | None = None,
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
        id=uuid.uuid4(),
        organization_id=organization_id,
        name=name,
        created_by=user_id,
        **{k: v for k, v in (profile or {}).items() if k in PROFILE_FIELDS},
    )
    session.add(workspace)
    await session.flush()
    session.add(
        WorkspaceMember(workspace_id=workspace.id, user_id=user_id, role=WorkspaceRole.MANAGER)
    )
    await session.flush()
    return workspace


@dataclass(frozen=True)
class OrganizationView:
    id: uuid.UUID
    name: str
    role: OrgRole
    account_type: str
    onboarded_at: datetime | None
    workspaces: list[Workspace]
    # The caller's effective role per workspace (owner/admin or their workspace role).
    workspace_roles: dict[uuid.UUID, str]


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
        await session.scalars(
            select(Workspace)
            .where(Workspace.archived_at.is_(None))
            .order_by(Workspace.created_at, Workspace.name)
        )
    ).all()
    own = dict(
        (
            await session.execute(
                select(WorkspaceMember.workspace_id, WorkspaceMember.role).where(
                    WorkspaceMember.user_id == user_id
                )
            )
        ).all()
    )
    org_role = {org.id: role for org, role in rows}
    by_org: dict[uuid.UUID, list[Workspace]] = {}
    roles: dict[uuid.UUID, dict[uuid.UUID, str]] = {}
    for ws in workspaces:
        by_org.setdefault(ws.organization_id, []).append(ws)
        r = org_role.get(ws.organization_id)
        effective = r.value if r in (OrgRole.OWNER, OrgRole.ADMIN) else own.get(ws.id)
        if effective is not None:
            roles.setdefault(ws.organization_id, {})[ws.id] = str(
                getattr(effective, "value", effective)
            )
    return [
        OrganizationView(
            id=org.id,
            name=org.name,
            role=role,
            account_type=org.account_type,
            onboarded_at=org.onboarded_at,
            workspaces=by_org.get(org.id, []),
            workspace_roles=roles.get(org.id, {}),
        )
        for org, role in rows
    ]


async def get_workspace(session: AsyncSession, workspace_id: uuid.UUID) -> Workspace:
    workspace = await session.get(Workspace, workspace_id)
    if workspace is None:
        raise NotFound("workspace")
    return workspace


async def _org_admin_role(session: AsyncSession, user_id: uuid.UUID, organization_id) -> OrgRole:
    role = await session.scalar(
        select(OrganizationMember.role).where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.user_id == user_id,
        )
    )
    if role is None:
        raise NotFound("organization")
    if role not in (OrgRole.OWNER, OrgRole.ADMIN):
        raise Forbidden("Only owners and admins can archive or restore workspaces")
    return role


async def set_archived(
    session: AsyncSession, user_id: uuid.UUID, workspace_id: uuid.UUID, archived: bool
) -> Workspace:
    """Archive (or restore) a workspace. Its data, members and history are kept;
    archived workspaces drop out of lists, stop syncing and refuse AI access."""
    workspace = await get_workspace(session, workspace_id)
    await _org_admin_role(session, user_id, workspace.organization_id)
    workspace.archived_at = datetime.now(UTC) if archived else None
    await session.flush()
    return workspace


async def archived_workspaces(
    session: AsyncSession, user_id: uuid.UUID, organization_id: uuid.UUID
) -> list[Workspace]:
    await _org_admin_role(session, user_id, organization_id)
    return list(
        (
            await session.scalars(
                select(Workspace)
                .where(
                    Workspace.organization_id == organization_id,
                    Workspace.archived_at.is_not(None),
                )
                .order_by(Workspace.archived_at.desc())
            )
        ).all()
    )
