"""Portal API: the signed-in user, their organizations and workspaces."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from getmatics import audit
from getmatics.auth.routes import current_user_id
from getmatics.db import tenant_session
from getmatics.integrations.models import Integration
from getmatics.tenancy import service
from getmatics.tenancy.models import Role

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


class CreateOrganization(Name):
    workspace_name: str | None = Field(default=None, max_length=120)


class WorkspaceOut(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    name: str
    # not_connected | connected | needs_reconnect | error | disconnected
    google_ads_status: str = "not_connected"


class OrganizationOut(BaseModel):
    id: uuid.UUID
    name: str
    role: Role
    workspaces: list[WorkspaceOut]


class MeOut(BaseModel):
    id: uuid.UUID
    email: str
    first_name: str | None
    last_name: str | None
    organizations: list[OrganizationOut]


def _ws(ws, google_ads_status: str = "not_connected") -> WorkspaceOut:
    return WorkspaceOut(
        id=ws.id,
        organization_id=ws.organization_id,
        name=ws.name,
        google_ads_status=google_ads_status,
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
            for ws_id, status in (
                await session.execute(
                    select(Integration.workspace_id, Integration.status).where(
                        Integration.provider == "google_ads"
                    )
                )
            ).all()
        }
    return MeOut(
        id=user.id,
        email=user.email,
        first_name=user.first_name,
        last_name=user.last_name,
        organizations=[
            OrganizationOut(
                id=o.id,
                name=o.name,
                role=o.role,
                workspaces=[_ws(w, statuses.get(w.id, "not_connected")) for w in o.workspaces],
            )
            for o in orgs
        ],
    )


@router.post("/organizations", response_model=OrganizationOut, status_code=201)
async def create_organization(body: CreateOrganization, user_id: UserId) -> OrganizationOut:
    async with tenant_session(user_id) as session:
        org, ws = await service.create_organization(
            session, user_id, body.name, (body.workspace_name or "").strip() or None
        )
        await audit.record(
            session, "organization.created", actor=user_id, organization_id=org.id, target=org.name
        )
    return OrganizationOut(id=org.id, name=org.name, role=Role.OWNER, workspaces=[_ws(ws)])


@router.post(
    "/organizations/{organization_id}/workspaces", response_model=WorkspaceOut, status_code=201
)
async def create_workspace(organization_id: uuid.UUID, body: Name, user_id: UserId) -> WorkspaceOut:
    try:
        async with tenant_session(user_id) as session:
            ws = await service.create_workspace(session, user_id, organization_id, body.name)
            await audit.record(
                session, "workspace.created", actor=user_id, workspace_id=ws.id, target=ws.name
            )
    except service.NotFound as exc:
        raise HTTPException(404, "Organization not found") from exc
    except service.Forbidden as exc:
        raise HTTPException(403, str(exc)) from exc
    return _ws(ws)


@router.get("/workspaces/{workspace_id}", response_model=WorkspaceOut)
async def get_workspace(workspace_id: uuid.UUID, user_id: UserId) -> WorkspaceOut:
    try:
        async with tenant_session(user_id) as session:
            ws = await service.get_workspace(session, workspace_id)
    except service.NotFound as exc:
        raise HTTPException(404, "Workspace not found") from exc
    return _ws(ws)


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
