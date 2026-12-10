"""Seed two test organizations for local development and tenant-isolation checks.

Run: uv run python -m getmatics.seed
Safe to run twice: existing seed users and organizations are left as they are.
Refuses to run in production.
"""

from __future__ import annotations

import asyncio
import uuid

from sqlalchemy import select

from getmatics.config import Environment, get_settings
from getmatics.db import system_session
from getmatics.tenancy.models import (
    Organization,
    OrganizationMember,
    Role,
    User,
    Workspace,
    WorkspaceMember,
    WorkspaceRole,
)

# Fixed ids so tests and docs can refer to them.
SEED = [
    {
        "user": ("seed_user_alpha", "alpha.owner@example.com", "Alpha", "Owner"),
        "user_id": uuid.UUID("00000000-0000-4000-a000-000000000001"),
        "org_id": uuid.UUID("00000000-0000-4000-a000-0000000000a1"),
        "org": "Alpha Outdoor Co (test)",
        "workspaces": [
            (uuid.UUID("00000000-0000-4000-a000-0000000000b1"), "Alpha US store"),
            (uuid.UUID("00000000-0000-4000-a000-0000000000b2"), "Alpha EU store"),
        ],
    },
    {
        "user": ("seed_user_bravo", "bravo.owner@example.com", "Bravo", "Owner"),
        "user_id": uuid.UUID("00000000-0000-4000-a000-000000000002"),
        "org_id": uuid.UUID("00000000-0000-4000-a000-0000000000a2"),
        "org": "Bravo Home Goods (test)",
        "workspaces": [(uuid.UUID("00000000-0000-4000-a000-0000000000b3"), "Bravo main")],
    },
]


async def seed() -> None:
    if get_settings().environment == Environment.PRODUCTION:
        raise SystemExit("Refusing to seed test data in production")
    async with system_session() as session:
        for item in SEED:
            if await session.get(Organization, item["org_id"]):
                continue
            workos_id, email, first, last = item["user"]
            user = await session.scalar(select(User).where(User.workos_user_id == workos_id))
            if user is None:
                user = User(
                    id=item["user_id"],
                    workos_user_id=workos_id,
                    email=email,
                    first_name=first,
                    last_name=last,
                )
                session.add(user)
                await session.flush()
            session.add(Organization(id=item["org_id"], name=item["org"], created_by=user.id))
            await session.flush()
            session.add(
                OrganizationMember(organization_id=item["org_id"], user_id=user.id, role=Role.OWNER)
            )
            for ws_id, ws_name in item["workspaces"]:
                session.add(
                    Workspace(
                        id=ws_id, organization_id=item["org_id"], name=ws_name, created_by=user.id
                    )
                )
                await session.flush()
                session.add(
                    WorkspaceMember(workspace_id=ws_id, user_id=user.id, role=WorkspaceRole.MANAGER)
                )
            await session.flush()
    print("Seeded two test organizations.")


if __name__ == "__main__":
    asyncio.run(seed())
