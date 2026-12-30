"""Portal API: the signed-in user, their organizations and workspaces."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from getmatics import audit
from getmatics.auth.routes import current_user_id
from getmatics.billing import plans
from getmatics.billing import service as billing
from getmatics.db import tenant_session
from getmatics.integrations import service as integrations_service
from getmatics.tenancy import permissions, service
from getmatics.tenancy.models import Organization, OrganizationMember, Role

router = APIRouter(prefix="/api", tags=["portal"])

UserId = Annotated[uuid.UUID, Depends(current_user_id)]


class Name(BaseModel):
    name: str = Field(min_length=1, max_length=120)

    @field_validator("name")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Name cannot be blank")
        return value


class Profile(BaseModel):
    """A workspace's business profile. Every field is optional and editable later."""

    website: str | None = Field(default=None, max_length=300)
    industry: str | None = Field(default=None, max_length=120)
    business_model: Literal["ecommerce", "lead_generation", "local", "saas", "other"] | None = None
    country: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    time_zone: str | None = Field(default=None, max_length=64)

    @field_validator("time_zone")
    @classmethod
    def _tz(cls, value: str | None) -> str | None:
        if value:
            try:
                ZoneInfo(value)
            except (ZoneInfoNotFoundError, ValueError) as exc:
                raise ValueError("Unknown time zone") from exc
        return value or None

    @field_validator("website", "industry")
    @classmethod
    def _blank(cls, value: str | None) -> str | None:
        return (value or "").strip() or None


class CreateOrganization(Name):
    workspace_name: str | None = Field(default=None, max_length=120)
    account_type: Literal["business", "agency"] = "business"
    profile: Profile | None = None
    # False while the person is still in onboarding (goals and connections follow).
    onboarding_complete: bool = True


class CreateWorkspace(Name):
    profile: Profile | None = None


class UpdateOrganization(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    account_type: Literal["business", "agency"] | None = None
    onboarding_complete: bool | None = None


class UpdateWorkspace(Profile):
    name: str | None = Field(default=None, min_length=1, max_length=120)


class PlanOut(BaseModel):
    name: plans.PlanName = "off"
    full: bool = True


class WorkspaceOut(Profile):
    id: uuid.UUID
    organization_id: uuid.UUID
    name: str
    # not_connected | connected | needs_reconnect | error | disconnected
    google_ads_status: str = "not_connected"
    # The caller's effective role here and what it allows (see tenancy/permissions.py).
    role: str | None = None
    capabilities: list[str] = []
    archived_at: datetime | None = None
    # What the workspace may use, see billing/plans.py.
    plan: PlanOut = PlanOut()


class OrganizationOut(BaseModel):
    id: uuid.UUID
    name: str
    role: Role
    account_type: str = "business"
    onboarding_complete: bool = True
    workspaces: list[WorkspaceOut]


class MeOut(BaseModel):
    id: uuid.UUID
    email: str
    first_name: str | None
    last_name: str | None
    organizations: list[OrganizationOut]


def _ws(
    ws,
    google_ads_status: str = "not_connected",
    role: str | None = None,
    plan: plans.Plan = plans.OFF,
) -> WorkspaceOut:
    return WorkspaceOut(
        id=ws.id,
        organization_id=ws.organization_id,
        name=ws.name,
        google_ads_status=google_ads_status,
        role=role,
        capabilities=permissions.capabilities(role),
        archived_at=ws.archived_at,
        plan=PlanOut(**plan.out()),
        **{f: getattr(ws, f) for f in service.PROFILE_FIELDS},
    )


def _org(o, statuses: dict, states: dict) -> OrganizationOut:
    return OrganizationOut(
        id=o.id,
        name=o.name,
        role=o.role,
        account_type=o.account_type,
        onboarding_complete=o.onboarded_at is not None,
        workspaces=[
            _ws(
                w,
                statuses.get(w.id, "not_connected"),
                o.workspace_roles.get(w.id),
                states.get(w.id, plans.OFF),
            )
            for w in o.workspaces
        ],
    )


@router.get("/me", response_model=MeOut)
async def me(user_id: UserId) -> MeOut:
    async with tenant_session(user_id) as session:
        user = await service.get_user(session, user_id)
        if user is None:
            raise HTTPException(401, "Not signed in")
        orgs = await service.list_organizations(session, user_id)
        statuses = {
            ws_id: status.value
            for ws_id, status in (await integrations_service.workspace_statuses(session)).items()
        }
    states = await plans.for_workspaces([w.id for o in orgs for w in o.workspaces])
    return MeOut(
        id=user.id,
        email=user.email,
        first_name=user.first_name,
        last_name=user.last_name,
        organizations=[_org(o, statuses, states) for o in orgs],
    )


@router.post("/organizations", response_model=OrganizationOut, status_code=201)
async def create_organization(body: CreateOrganization, user_id: UserId) -> OrganizationOut:
    async with tenant_session(user_id) as session:
        org, ws = await service.create_organization(
            session,
            user_id,
            body.name,
            (body.workspace_name or "").strip() or None,
            account_type=body.account_type,
            profile=body.profile.model_dump() if body.profile else None,
            onboarded=body.onboarding_complete,
        )
        await audit.record(
            session,
            "organization.created",
            actor=user_id,
            organization_id=org.id,
            target=org.name,
            details={"account_type": body.account_type},
        )
    return OrganizationOut(
        id=org.id,
        name=org.name,
        role=Role.OWNER,
        account_type=org.account_type,
        onboarding_complete=org.onboarded_at is not None,
        workspaces=[_ws(ws, role="owner", plan=await plans.for_workspace(ws.id))],
    )


@router.patch("/organizations/{organization_id}", response_model=OrganizationOut)
async def update_organization(
    organization_id: uuid.UUID, body: UpdateOrganization, user_id: UserId
) -> OrganizationOut:
    """Owners and admins: rename, switch business/agency, finish onboarding."""
    changes = body.model_dump(exclude_unset=True)
    async with tenant_session(user_id) as session:
        org = await session.get(Organization, organization_id)
        if org is None:
            raise HTTPException(404, "Organization not found")
        role = await session.scalar(
            select(OrganizationMember.role).where(
                OrganizationMember.organization_id == organization_id,
                OrganizationMember.user_id == user_id,
            )
        )
        if role not in (Role.OWNER, Role.ADMIN):
            raise HTTPException(403, "Only owners and admins can change the organization")
        if changes.get("name"):
            org.name = changes["name"].strip()
        if changes.get("account_type"):
            org.account_type = changes["account_type"]
        if changes.get("onboarding_complete") and org.onboarded_at is None:
            org.onboarded_at = datetime.now(UTC)
        await audit.record(
            session,
            "organization.updated",
            actor=user_id,
            organization_id=org.id,
            target=org.name,
            details={k: v for k, v in changes.items() if k != "name"} or None,
        )
        orgs = await service.list_organizations(session, user_id)
    view = next(o for o in orgs if o.id == organization_id)
    return _org(view, {}, await plans.for_workspaces([w.id for w in view.workspaces]))


@router.post(
    "/organizations/{organization_id}/workspaces", response_model=WorkspaceOut, status_code=201
)
async def create_workspace(
    organization_id: uuid.UUID, body: CreateWorkspace, user_id: UserId
) -> WorkspaceOut:
    try:
        async with tenant_session(user_id) as session:
            ws = await service.create_workspace(
                session,
                user_id,
                organization_id,
                body.name,
                profile=body.profile.model_dump() if body.profile else None,
            )
            await audit.record(
                session, "workspace.created", actor=user_id, workspace_id=ws.id, target=ws.name
            )
    except service.NotFound as exc:
        raise HTTPException(404, "Organization not found") from exc
    except service.Forbidden as exc:
        raise HTTPException(403, str(exc)) from exc
    return _ws(ws, role="manager", plan=await plans.for_workspace(ws.id))


@router.get("/workspaces/{workspace_id}", response_model=WorkspaceOut)
async def get_workspace(workspace_id: uuid.UUID, user_id: UserId) -> WorkspaceOut:
    try:
        async with tenant_session(user_id) as session:
            ws = await service.get_workspace(session, workspace_id)
            role = await permissions.workspace_role(session, workspace_id)
    except service.NotFound as exc:
        raise HTTPException(404, "Workspace not found") from exc
    return _ws(ws, role=role, plan=await plans.for_workspace(ws.id))


@router.patch("/workspaces/{workspace_id}", response_model=WorkspaceOut)
async def update_workspace(
    workspace_id: uuid.UUID, body: UpdateWorkspace, user_id: UserId
) -> WorkspaceOut:
    """Owners, admins and managers: rename and edit the business profile."""
    changes = body.model_dump(exclude_unset=True)
    try:
        async with tenant_session(user_id) as session:
            ws = await service.get_workspace(session, workspace_id)
            role = await permissions.workspace_role(session, workspace_id)
            if not permissions.can(role, "manage"):
                raise service.Forbidden("Only owners, admins and managers can edit the workspace")
            if changes.get("name"):
                ws.name = changes.pop("name").strip()
            changes.pop("name", None)
            for field, value in changes.items():
                setattr(ws, field, value)
            await session.flush()
            await audit.record(
                session,
                "workspace.updated",
                actor=user_id,
                workspace_id=ws.id,
                target=ws.name,
                details={"fields": sorted(body.model_dump(exclude_unset=True))},
            )
    except service.NotFound as exc:
        raise HTTPException(404, "Workspace not found") from exc
    except service.Forbidden as exc:
        raise HTTPException(403, str(exc)) from exc
    return _ws(ws, role=role, plan=await plans.for_workspace(ws.id))


async def _set_archived(workspace_id: uuid.UUID, user_id: uuid.UUID, archived: bool):
    sub = await billing.current(workspace_id) if archived else None
    if sub and sub["ends_at"] is None:
        async with tenant_session(user_id) as session:
            if await permissions.workspace_role(session, workspace_id) in ("owner", "admin"):
                raise HTTPException(
                    409,
                    "This workspace has a Pro plan that would keep being charged. Cancel it "
                    "under Settings > Billing & Plan first, then archive.",
                )
    try:
        async with tenant_session(user_id) as session:
            ws = await service.set_archived(session, user_id, workspace_id, archived)
            await audit.record(
                session,
                "workspace.archived" if archived else "workspace.restored",
                actor=user_id,
                workspace_id=ws.id,
                target=ws.name,
            )
            role = await permissions.workspace_role(session, workspace_id)
    except service.NotFound as exc:
        raise HTTPException(404, "Workspace not found") from exc
    except service.Forbidden as exc:
        raise HTTPException(403, str(exc)) from exc
    return _ws(ws, role=role, plan=await plans.for_workspace(ws.id))


@router.post("/workspaces/{workspace_id}/archive", response_model=WorkspaceOut)
async def archive_workspace(workspace_id: uuid.UUID, user_id: UserId) -> WorkspaceOut:
    """Owners and admins: hide a client workspace. Data, members and history are kept;
    syncing stops and AI connections are refused until it is restored."""
    return await _set_archived(workspace_id, user_id, True)


@router.post("/workspaces/{workspace_id}/restore", response_model=WorkspaceOut)
async def restore_workspace(workspace_id: uuid.UUID, user_id: UserId) -> WorkspaceOut:
    return await _set_archived(workspace_id, user_id, False)


@router.get(
    "/organizations/{organization_id}/archived-workspaces", response_model=list[WorkspaceOut]
)
async def archived_workspaces(organization_id: uuid.UUID, user_id: UserId) -> list[WorkspaceOut]:
    try:
        async with tenant_session(user_id) as session:
            rows = await service.archived_workspaces(session, user_id, organization_id)
    except service.NotFound as exc:
        raise HTTPException(404, "Organization not found") from exc
    except service.Forbidden as exc:
        raise HTTPException(403, str(exc)) from exc
    return [_ws(w) for w in rows]


class AuditEventOut(BaseModel):
    occurred_at: datetime
    action: str
    workspace_id: uuid.UUID | None
    actor_user_id: uuid.UUID | None
    target: str | None
    details: dict | None


@router.get("/organizations/{organization_id}/audit-events", response_model=list[AuditEventOut])
async def audit_events(
    organization_id: uuid.UUID, user_id: UserId, limit: int = 100
) -> list[AuditEventOut]:
    """Owners and admins see their organization's log; others get an empty list."""
    async with tenant_session(user_id) as session:
        rows = await audit.list_events(session, organization_id, limit)
    return [AuditEventOut(**{k: r[k] for k in AuditEventOut.model_fields}) for r in rows]
