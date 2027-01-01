"""What each role may do. One table, used by the REST routes, the OAuth consent
and the MCP tools; Row Level Security enforces reading and managing underneath.

Effective role in a workspace = the organization role when it is owner or admin,
otherwise the workspace role (manager, analyst, viewer, client_viewer).
"""

from __future__ import annotations

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

ROLES = ("owner", "admin", "manager", "analyst", "viewer", "client_viewer")

ROLE_LABELS = {
    "owner": "Owner",
    "admin": "Admin",
    "manager": "Manager",
    "analyst": "Analyst",
    "viewer": "Viewer",
    "client_viewer": "Client viewer",
}

_ALL = set(ROLES)
_STAFF = _ALL - {"client_viewer"}
CAPABILITIES: dict[str, set[str]] = {
    "read": _ALL,  # dashboards, insights, reports
    "export": {"owner", "admin", "manager", "analyst"},  # CSV downloads
    "ai": {"owner", "admin", "manager", "analyst"},  # connect ChatGPT, MCP tool calls
    "view_integrations": _STAFF,  # connection details (Google login email)
    "view_team": _STAFF,
    "manage": {"owner", "admin", "manager"},  # accounts, goals, profile, sync
    "invite": {"owner", "admin", "manager"},
}


def can(role: str | None, capability: str) -> bool:
    return role is not None and role in CAPABILITIES[capability]


def capabilities(role: str | None) -> list[str]:
    return sorted(c for c, roles in CAPABILITIES.items() if role in roles)


async def workspace_role(session: AsyncSession, workspace_id: uuid.UUID) -> str | None:
    """The caller's effective role, read under their own tenant session."""
    return await session.scalar(text("SELECT app_workspace_role(:ws)"), {"ws": workspace_id})


# Who may give which workspace role (a manager cannot make admins).
def can_grant_workspace_role(granter: str | None, role: str) -> bool:
    if granter in ("owner", "admin"):
        return role in ("manager", "analyst", "viewer", "client_viewer")
    if granter == "manager":
        return role in ("manager", "analyst", "viewer", "client_viewer")
    return False
