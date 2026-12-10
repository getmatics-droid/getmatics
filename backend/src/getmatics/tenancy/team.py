"""Team: members, roles and invitations, for an organization and its workspaces.

Permission checks run in the caller's tenant session (so Row Level Security decides
what they can see); membership rows are then written in a system session, because
the change affects another user's rows. Every change is audited.

Invitations: one email, one role, one target (the organization as admin, or one
workspace with a workspace role). Only a signed-in user whose VERIFIED email equals
the invited email can accept. The link token is stored as a SHA-256 hash.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import and_, delete, func, select, update

from getmatics import audit
from getmatics.auth.routes import current_user_id
from getmatics.config import get_settings
from getmatics.db import system_session, tenant_session
from getmatics.tenancy import permissions
from getmatics.tenancy.models import (
    Invitation,
    Organization,
    OrganizationMember,
    OrgRole,
    User,
    Workspace,
    WorkspaceMember,
    WorkspaceRole,
)

router = APIRouter(prefix="/api", tags=["team"])
UserId = Annotated[uuid.UUID, Depends(current_user_id)]

INVITE_DAYS = 14
WorkspaceRoleName = Literal["manager", "analyst", "viewer", "client_viewer"]


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _invite_link(token: str) -> str:
    return f"{get_settings().app_base_url.rstrip('/')}/app/invite/?token={token}"


def _name(u: User) -> str | None:
    full = " ".join(p for p in (u.first_name, u.last_name) if p)
    return full or None


# --------------------------------------------------------------------- models


class MemberWorkspace(BaseModel):
    id: uuid.UUID
    name: str
    role: str


class MemberOut(BaseModel):
    user_id: uuid.UUID
    email: str
    name: str | None
    role: str  # effective role in this view: owner | admin | manager | analyst | ...
    org_role: str
    workspaces: list[MemberWorkspace] = []
    is_you: bool = False


class InvitationOut(BaseModel):
    id: uuid.UUID
    email: str
    role: str  # admin, or the workspace role
    workspace_id: uuid.UUID | None
    workspace_name: str | None
    status: str  # pending | expired | accepted | revoked
    created_at: datetime
    expires_at: datetime
    emailed: bool
    link: str | None = None  # only right after creating or resending


class TeamOut(BaseModel):
    members: list[MemberOut]
    invitations: list[InvitationOut]
    can_invite: bool
    can_manage_admins: bool
    roles: dict[str, str] = permissions.ROLE_LABELS


_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class AdminInviteIn(BaseModel):
    email: str = Field(max_length=254)

    @field_validator("email")
    @classmethod
    def _valid(cls, v: str) -> str:
        v = v.strip().lower()
        if not _EMAIL.match(v):
            raise ValueError("Enter a valid email address")
        return v


class InviteIn(AdminInviteIn):
    role: WorkspaceRoleName


class RoleIn(BaseModel):
    role: WorkspaceRoleName


class OrgRoleIn(BaseModel):
    role: Literal["admin", "member"]


class PendingOut(BaseModel):
    id: uuid.UUID
    organization_name: str
    workspace_name: str | None
    role: str
    invited_by: str | None
    expires_at: datetime


class AcceptIn(BaseModel):
    id: uuid.UUID | None = None
    token: str | None = Field(default=None, max_length=200)


class AcceptOut(BaseModel):
    organization_id: uuid.UUID
    workspace_id: uuid.UUID | None


# -------------------------------------------------------------------- helpers


def _status(inv: Invitation, now: datetime) -> str:
    if inv.accepted_at:
        return "accepted"
    if inv.revoked_at:
        return "revoked"
    if inv.expires_at <= now:
        return "expired"
    return "pending"


def _inv_out(inv: Invitation, ws_names: dict[uuid.UUID, str], link: str | None = None):
    return InvitationOut(
        id=inv.id,
        email=inv.email,
        role=inv.workspace_role.value if inv.workspace_role else inv.org_role.value,
        workspace_id=inv.workspace_id,
        workspace_name=ws_names.get(inv.workspace_id) if inv.workspace_id else None,
        status=_status(inv, datetime.now(UTC)),
        created_at=inv.created_at,
        expires_at=inv.expires_at,
        emailed=bool(inv.workos_invitation_id),
        link=link,
    )


async def _org_role(session, org_id: uuid.UUID, user_id: uuid.UUID) -> OrgRole | None:
    return await session.scalar(
        select(OrganizationMember.role).where(
            OrganizationMember.organization_id == org_id, OrganizationMember.user_id == user_id
        )
    )


async def _workspace_or_404(session, workspace_id: uuid.UUID) -> Workspace:
    ws = await session.get(Workspace, workspace_id)
    if ws is None:
        raise HTTPException(404, "Workspace not found")
    return ws


def _idp(request: Request):
    return request.app.state.identity_provider


async def _email_invite(request: Request, email: str) -> str | None:
    send = getattr(_idp(request), "send_invitation", None)
    return await send(email, INVITE_DAYS) if send else None


async def _revoke_email(request: Request, workos_id: str | None) -> None:
    revoke = getattr(_idp(request), "revoke_invitation", None)
    if revoke and workos_id:
        await revoke(workos_id)


# ------------------------------------------------------------- workspace team


@router.get("/workspaces/{workspace_id}/team", response_model=TeamOut)
async def workspace_team(workspace_id: uuid.UUID, user_id: UserId) -> TeamOut:
    async with tenant_session(user_id) as s:
        ws = await _workspace_or_404(s, workspace_id)
        role = await permissions.workspace_role(s, workspace_id)
        if not permissions.can(role, "view_team"):
            raise HTTPException(403, "Your role cannot see the team")
        can_invite = permissions.can(role, "invite")
        invites = (
            (
                await s.scalars(
                    select(Invitation)
                    .where(Invitation.workspace_id == workspace_id)
                    .order_by(Invitation.created_at.desc())
                )
            ).all()
            if can_invite
            else []
        )
    async with system_session() as sys:
        admins = (
            await sys.execute(
                select(User, OrganizationMember.role)
                .join(OrganizationMember, OrganizationMember.user_id == User.id)
                .where(
                    OrganizationMember.organization_id == ws.organization_id,
                    OrganizationMember.role.in_([OrgRole.OWNER, OrgRole.ADMIN]),
                )
            )
        ).all()
        members = (
            await sys.execute(
                select(User, WorkspaceMember.role, OrganizationMember.role)
                .join(WorkspaceMember, WorkspaceMember.user_id == User.id)
                .join(
                    OrganizationMember,
                    and_(
                        OrganizationMember.user_id == User.id,
                        OrganizationMember.organization_id == ws.organization_id,
                    ),
                )
                .where(WorkspaceMember.workspace_id == workspace_id)
            )
        ).all()
    out: dict[uuid.UUID, MemberOut] = {}
    for u, r in admins:
        out[u.id] = MemberOut(
            user_id=u.id, email=u.email, name=_name(u), role=r.value, org_role=r.value
        )
    for u, wr, org_r in members:
        if u.id not in out:
            out[u.id] = MemberOut(
                user_id=u.id, email=u.email, name=_name(u), role=wr.value, org_role=org_r.value
            )
    for m in out.values():
        m.is_you = m.user_id == user_id
    order = {r: i for i, r in enumerate(permissions.ROLES)}
    return TeamOut(
        members=sorted(out.values(), key=lambda m: (order.get(m.role, 9), m.email)),
        invitations=[
            _inv_out(i, {ws.id: ws.name}) for i in invites if not i.accepted_at and not i.revoked_at
        ],
        can_invite=can_invite,
        can_manage_admins=role in ("owner", "admin"),
    )


@router.post(
    "/workspaces/{workspace_id}/invitations", response_model=InvitationOut, status_code=201
)
async def invite_to_workspace(
    workspace_id: uuid.UUID, body: InviteIn, user_id: UserId, request: Request
) -> InvitationOut:
    email = str(body.email).strip().lower()
    async with tenant_session(user_id) as s:
        ws = await _workspace_or_404(s, workspace_id)
        role = await permissions.workspace_role(s, workspace_id)
        if not permissions.can(role, "invite"):
            raise HTTPException(403, "Only owners, admins and managers can invite")
        if not permissions.can_grant_workspace_role(role, body.role):
            raise HTTPException(403, "You cannot give that role")
    await _refuse_duplicates(ws.organization_id, email, workspace_id)
    token = secrets.token_urlsafe(32)
    workos_id = await _email_invite(request, email)
    now = datetime.now(UTC)
    async with tenant_session(user_id) as s:
        inv = Invitation(
            id=uuid.uuid4(),
            organization_id=ws.organization_id,
            workspace_id=workspace_id,
            email=email,
            org_role=OrgRole.MEMBER,
            workspace_role=WorkspaceRole(body.role),
            token_hash=_hash(token),
            invited_by=user_id,
            expires_at=now + timedelta(days=INVITE_DAYS),
            last_sent_at=now,
            workos_invitation_id=workos_id,
        )
        s.add(inv)
        await s.flush()
        await audit.record(
            s,
            "invitation.sent",
            actor=user_id,
            workspace_id=workspace_id,
            target=email,
            details={"role": body.role, "emailed": bool(workos_id)},
        )
        return _inv_out(inv, {ws.id: ws.name}, link=_invite_link(token))


async def _refuse_duplicates(org_id: uuid.UUID, email: str, workspace_id: uuid.UUID | None):
    now = datetime.now(UTC)
    async with system_session() as sys:
        user = await sys.scalar(select(User).where(func.lower(User.email) == email))
        if user is not None:
            org_role = await _org_role(sys, org_id, user.id)
            if org_role in (OrgRole.OWNER, OrgRole.ADMIN):
                raise HTTPException(409, "This person already has access as an owner or admin")
            if workspace_id is not None and await sys.scalar(
                select(WorkspaceMember.role).where(
                    WorkspaceMember.workspace_id == workspace_id,
                    WorkspaceMember.user_id == user.id,
                )
            ):
                raise HTTPException(409, "This person is already a member of this workspace")
        pending = await sys.scalar(
            select(Invitation.id).where(
                Invitation.organization_id == org_id,
                Invitation.email == email,
                Invitation.accepted_at.is_(None),
                Invitation.revoked_at.is_(None),
                Invitation.expires_at > now,
                Invitation.workspace_id.is_(None)
                if workspace_id is None
                else Invitation.workspace_id == workspace_id,
            )
        )
        if pending:
            raise HTTPException(409, "An invitation to this email is already pending")


# ---------------------------------------------------------- organization team


@router.get("/organizations/{organization_id}/team", response_model=TeamOut)
async def organization_team(organization_id: uuid.UUID, user_id: UserId) -> TeamOut:
    """Owners and admins: everyone in the organization, with their workspaces."""
    async with tenant_session(user_id) as s:
        role = await _org_role(s, organization_id, user_id)
        if role not in (OrgRole.OWNER, OrgRole.ADMIN):
            raise HTTPException(403, "Only owners and admins can see the whole team")
        invites = (
            await s.scalars(
                select(Invitation)
                .where(
                    Invitation.organization_id == organization_id,
                    Invitation.accepted_at.is_(None),
                    Invitation.revoked_at.is_(None),
                )
                .order_by(Invitation.created_at.desc())
            )
        ).all()
        workspaces = {
            w.id: w.name
            for w in (
                await s.scalars(
                    select(Workspace).where(Workspace.organization_id == organization_id)
                )
            ).all()
        }
    async with system_session() as sys:
        rows = (
            await sys.execute(
                select(User, OrganizationMember.role)
                .join(OrganizationMember, OrganizationMember.user_id == User.id)
                .where(OrganizationMember.organization_id == organization_id)
            )
        ).all()
        wm = (
            await sys.execute(
                select(
                    WorkspaceMember.user_id, WorkspaceMember.workspace_id, WorkspaceMember.role
                ).where(WorkspaceMember.workspace_id.in_(list(workspaces) or [uuid.uuid4()]))
            )
        ).all()
    per_user: dict[uuid.UUID, list[MemberWorkspace]] = {}
    for uid, wsid, r in wm:
        per_user.setdefault(uid, []).append(
            MemberWorkspace(id=wsid, name=workspaces.get(wsid, ""), role=r.value)
        )
    order = {r: i for i, r in enumerate(permissions.ROLES)}
    members = [
        MemberOut(
            user_id=u.id,
            email=u.email,
            name=_name(u),
            role=r.value,
            org_role=r.value,
            workspaces=[] if r in (OrgRole.OWNER, OrgRole.ADMIN) else per_user.get(u.id, []),
            is_you=u.id == user_id,
        )
        for u, r in rows
    ]
    return TeamOut(
        members=sorted(members, key=lambda m: (order.get(m.role, 9), m.email)),
        invitations=[_inv_out(i, workspaces) for i in invites],
        can_invite=True,
        can_manage_admins=True,
    )


@router.post(
    "/organizations/{organization_id}/invitations", response_model=InvitationOut, status_code=201
)
async def invite_admin(
    organization_id: uuid.UUID, body: AdminInviteIn, user_id: UserId, request: Request
) -> InvitationOut:
    """Invite an organization admin (sees and manages every workspace)."""
    email = str(body.email).strip().lower()
    async with tenant_session(user_id) as s:
        if await _org_role(s, organization_id, user_id) not in (OrgRole.OWNER, OrgRole.ADMIN):
            raise HTTPException(403, "Only owners and admins can invite admins")
    await _refuse_duplicates(organization_id, email, None)
    token = secrets.token_urlsafe(32)
    workos_id = await _email_invite(request, email)
    now = datetime.now(UTC)
    async with tenant_session(user_id) as s:
        inv = Invitation(
            id=uuid.uuid4(),
            organization_id=organization_id,
            email=email,
            org_role=OrgRole.ADMIN,
            token_hash=_hash(token),
            invited_by=user_id,
            expires_at=now + timedelta(days=INVITE_DAYS),
            last_sent_at=now,
            workos_invitation_id=workos_id,
        )
        s.add(inv)
        await s.flush()
        await audit.record(
            s,
            "invitation.sent",
            actor=user_id,
            organization_id=organization_id,
            target=email,
            details={"role": "admin", "emailed": bool(workos_id)},
        )
        return _inv_out(inv, {}, link=_invite_link(token))


@router.post("/invitations/{invitation_id}/resend", response_model=InvitationOut)
async def resend(invitation_id: uuid.UUID, user_id: UserId, request: Request) -> InvitationOut:
    """New link and new email; the old link stops working."""
    async with tenant_session(user_id) as s:
        inv = await s.get(Invitation, invitation_id)  # RLS: only who may manage it
        if inv is None or inv.accepted_at or inv.revoked_at:
            raise HTTPException(404, "Invitation not found")
        old_workos = inv.workos_invitation_id
    await _revoke_email(request, old_workos)
    workos_id = await _email_invite(request, inv.email)
    token = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    async with tenant_session(user_id) as s:
        inv = await s.get(Invitation, invitation_id)
        inv.token_hash = _hash(token)
        inv.expires_at = now + timedelta(days=INVITE_DAYS)
        inv.last_sent_at = now
        inv.workos_invitation_id = workos_id
        names = {}
        if inv.workspace_id:
            ws = await s.get(Workspace, inv.workspace_id)
            names = {ws.id: ws.name} if ws else {}
        await audit.record(
            s,
            "invitation.resent",
            actor=user_id,
            organization_id=inv.organization_id,
            target=inv.email,
        )
        return _inv_out(inv, names, link=_invite_link(token))


@router.post("/invitations/{invitation_id}/revoke", status_code=204)
async def revoke(invitation_id: uuid.UUID, user_id: UserId, request: Request) -> None:
    async with tenant_session(user_id) as s:
        inv = await s.get(Invitation, invitation_id)
        if inv is None or inv.accepted_at:
            raise HTTPException(404, "Invitation not found")
        inv.revoked_at = inv.revoked_at or datetime.now(UTC)
        workos_id = inv.workos_invitation_id
        await audit.record(
            s,
            "invitation.revoked",
            actor=user_id,
            organization_id=inv.organization_id,
            target=inv.email,
        )
    await _revoke_email(request, workos_id)


# ------------------------------------------------------------------ accepting


def _open_invites(email: str):
    now = datetime.now(UTC)
    return (
        Invitation.email == email,
        Invitation.accepted_at.is_(None),
        Invitation.revoked_at.is_(None),
        Invitation.expires_at > now,
    )


@router.get("/invitations/pending", response_model=list[PendingOut])
async def pending(user_id: UserId) -> list[PendingOut]:
    """Invitations waiting for the signed-in user (verified email only)."""
    async with system_session() as sys:
        user = await sys.get(User, user_id)
        if user is None or not user.email_verified:
            return []
        rows = (
            await sys.execute(
                select(Invitation, Organization.name, Workspace.name, User.email)
                .join(Organization, Organization.id == Invitation.organization_id)
                .outerjoin(Workspace, Workspace.id == Invitation.workspace_id)
                .outerjoin(User, User.id == Invitation.invited_by)
                .where(*_open_invites(user.email.lower()))
                .order_by(Invitation.created_at)
            )
        ).all()
    return [
        PendingOut(
            id=i.id,
            organization_name=org,
            workspace_name=ws,
            role=i.workspace_role.value if i.workspace_role else i.org_role.value,
            invited_by=by,
            expires_at=i.expires_at,
        )
        for i, org, ws, by in rows
    ]


@router.post("/invitations/accept", response_model=AcceptOut)
async def accept(body: AcceptIn, user_id: UserId) -> AcceptOut:
    if not body.id and not body.token:
        raise HTTPException(422, "id or token is required")
    async with system_session() as sys:
        user = await sys.get(User, user_id)
        if user is None:
            raise HTTPException(401, "Not signed in")
        cond = Invitation.id == body.id if body.id else Invitation.token_hash == _hash(body.token)
        inv = await sys.scalar(select(Invitation).where(cond).with_for_update())
        now = datetime.now(UTC)
        if inv is None or _status(inv, now) != "pending":
            raise HTTPException(404, "This invitation is no longer valid. Ask for a new one.")
        if inv.email != user.email.lower():
            raise HTTPException(
                403, f"This invitation is for another email. Sign in as {inv.email} to accept it."
            )
        if not user.email_verified:
            raise HTTPException(403, "Verify your email address first, then accept again.")
        current = await _org_role(sys, inv.organization_id, user_id)
        if current is None:
            sys.add(
                OrganizationMember(
                    organization_id=inv.organization_id, user_id=user_id, role=inv.org_role
                )
            )
        elif inv.org_role == OrgRole.ADMIN and current == OrgRole.MEMBER:
            await sys.execute(
                update(OrganizationMember)
                .where(
                    OrganizationMember.organization_id == inv.organization_id,
                    OrganizationMember.user_id == user_id,
                )
                .values(role=OrgRole.ADMIN)
            )
        if inv.workspace_id and inv.workspace_role:
            existing = await sys.get(WorkspaceMember, (inv.workspace_id, user_id))
            if existing is None:
                sys.add(
                    WorkspaceMember(
                        workspace_id=inv.workspace_id, user_id=user_id, role=inv.workspace_role
                    )
                )
            else:
                existing.role = inv.workspace_role
        inv.accepted_at = now
        inv.accepted_by = user_id
        await sys.flush()
        await audit.record(
            sys,
            "invitation.accepted",
            actor=user_id,
            organization_id=inv.organization_id,
            workspace_id=inv.workspace_id,
            target=inv.email,
            details={"role": (inv.workspace_role or inv.org_role).value},
        )
        return AcceptOut(organization_id=inv.organization_id, workspace_id=inv.workspace_id)


# --------------------------------------------------------- changing members


async def _count_owners(sys, org_id: uuid.UUID) -> int:
    return await sys.scalar(
        select(func.count())
        .select_from(OrganizationMember)
        .where(
            OrganizationMember.organization_id == org_id, OrganizationMember.role == OrgRole.OWNER
        )
    )


@router.put("/workspaces/{workspace_id}/members/{member_id}", response_model=MemberOut)
async def set_workspace_role(
    workspace_id: uuid.UUID, member_id: uuid.UUID, body: RoleIn, user_id: UserId
) -> MemberOut:
    async with tenant_session(user_id) as s:
        ws = await _workspace_or_404(s, workspace_id)
        role = await permissions.workspace_role(s, workspace_id)
        if not permissions.can_grant_workspace_role(role, body.role):
            raise HTTPException(403, "You cannot change roles in this workspace")
    if member_id == user_id:
        raise HTTPException(409, "You cannot change your own role")
    async with system_session() as sys:
        if await _org_role(sys, ws.organization_id, member_id) in (OrgRole.OWNER, OrgRole.ADMIN):
            raise HTTPException(409, "Owners and admins have access to every workspace")
        m = await sys.get(WorkspaceMember, (workspace_id, member_id))
        if m is None:
            raise HTTPException(404, "Member not found")
        before = m.role.value
        m.role = WorkspaceRole(body.role)
        u = await sys.get(User, member_id)
        await audit.record(
            sys,
            "member.role_changed",
            actor=user_id,
            workspace_id=workspace_id,
            target=u.email,
            details={"from": before, "to": body.role},
        )
        return MemberOut(
            user_id=u.id, email=u.email, name=_name(u), role=body.role, org_role="member"
        )


@router.delete("/workspaces/{workspace_id}/members/{member_id}", status_code=204)
async def remove_from_workspace(
    workspace_id: uuid.UUID, member_id: uuid.UUID, user_id: UserId
) -> None:
    async with tenant_session(user_id) as s:
        ws = await _workspace_or_404(s, workspace_id)
        role = await permissions.workspace_role(s, workspace_id)
        if not permissions.can(role, "invite"):
            raise HTTPException(403, "You cannot remove members from this workspace")
    async with system_session() as sys:
        if await _org_role(sys, ws.organization_id, member_id) in (OrgRole.OWNER, OrgRole.ADMIN):
            raise HTTPException(409, "Change their organization role first")
        res = await sys.execute(
            delete(WorkspaceMember).where(
                WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == member_id
            )
        )
        if not res.rowcount:
            raise HTTPException(404, "Member not found")
        # AI connections of that person to this workspace stop working at once.
        await _revoke_ai(sys, member_id, [workspace_id])
        u = await sys.get(User, member_id)
        await audit.record(
            sys,
            "member.removed",
            actor=user_id,
            workspace_id=workspace_id,
            target=u.email if u else str(member_id),
        )


@router.put("/organizations/{organization_id}/members/{member_id}", response_model=MemberOut)
async def set_org_role(
    organization_id: uuid.UUID, member_id: uuid.UUID, body: OrgRoleIn, user_id: UserId
) -> MemberOut:
    async with tenant_session(user_id) as s:
        mine = await _org_role(s, organization_id, user_id)
    if mine not in (OrgRole.OWNER, OrgRole.ADMIN):
        raise HTTPException(403, "Only owners and admins can change organization roles")
    if member_id == user_id:
        raise HTTPException(409, "You cannot change your own role")
    async with system_session() as sys:
        m = await sys.get(OrganizationMember, (organization_id, member_id))
        if m is None:
            raise HTTPException(404, "Member not found")
        if m.role == OrgRole.OWNER:
            raise HTTPException(409, "An owner's role cannot be changed here")
        before = m.role.value
        m.role = OrgRole(body.role)
        u = await sys.get(User, member_id)
        await audit.record(
            sys,
            "member.role_changed",
            actor=user_id,
            organization_id=organization_id,
            target=u.email,
            details={"from": before, "to": body.role},
        )
        return MemberOut(
            user_id=u.id, email=u.email, name=_name(u), role=body.role, org_role=body.role
        )


@router.delete("/organizations/{organization_id}/members/{member_id}", status_code=204)
async def remove_from_organization(
    organization_id: uuid.UUID, member_id: uuid.UUID, user_id: UserId
) -> None:
    async with tenant_session(user_id) as s:
        mine = await _org_role(s, organization_id, user_id)
    if mine not in (OrgRole.OWNER, OrgRole.ADMIN):
        raise HTTPException(403, "Only owners and admins can remove people")
    async with system_session() as sys:
        m = await sys.get(OrganizationMember, (organization_id, member_id))
        if m is None:
            raise HTTPException(404, "Member not found")
        if m.role == OrgRole.OWNER and (
            mine != OrgRole.OWNER or await _count_owners(sys, organization_id) <= 1
        ):
            raise HTTPException(409, "The last owner cannot be removed")
        ws_ids = (
            await sys.scalars(
                select(Workspace.id).where(Workspace.organization_id == organization_id)
            )
        ).all()
        await sys.execute(
            delete(WorkspaceMember).where(
                WorkspaceMember.user_id == member_id, WorkspaceMember.workspace_id.in_(ws_ids)
            )
        )
        await sys.delete(m)
        await _revoke_ai(sys, member_id, list(ws_ids))
        u = await sys.get(User, member_id)
        await audit.record(
            sys,
            "member.removed",
            actor=user_id,
            organization_id=organization_id,
            target=u.email if u else str(member_id),
        )


async def _revoke_ai(sys, member_id: uuid.UUID, workspace_ids: list[uuid.UUID]) -> None:
    """Removing someone also revokes their AI connections to those workspaces."""
    from getmatics.oauth.models import AiConnection  # local import: avoids a cycle

    if not workspace_ids:
        return
    await sys.execute(
        update(AiConnection)
        .where(
            AiConnection.user_id == member_id,
            AiConnection.workspace_id.in_(workspace_ids),
            AiConnection.revoked_at.is_(None),
        )
        .values(revoked_at=datetime.now(UTC))
    )
