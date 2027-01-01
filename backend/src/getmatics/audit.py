"""Audit log of security-relevant actions (connections, AI access, exports).

Events are written in the same transaction as the action they describe, so an
action that rolls back leaves no event and an event never exists without its
action. Never put secrets, tokens or report contents in ``details``.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    String,
    Table,
    Text,
    Uuid,
    func,
    insert,
    literal,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.tenancy.models import Base, Workspace

audit_events = Table(
    "audit_events",
    Base.metadata,
    Column("id", Uuid, primary_key=True, default=uuid.uuid4),
    Column("occurred_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("organization_id", Uuid, ForeignKey("organizations.id"), nullable=False),
    Column("workspace_id", Uuid, ForeignKey("workspaces.id")),
    Column("actor_user_id", Uuid, ForeignKey("users.id")),
    Column("action", String(64), nullable=False),
    Column("target", Text),
    Column("details", JSONB),
)

ACTIONS = {
    "organization.created",
    "workspace.created",
    "organization.updated",
    "workspace.updated",
    "workspace.archived",
    "workspace.restored",
    "invitation.sent",
    "invitation.resent",
    "invitation.revoked",
    "invitation.accepted",
    "member.role_changed",
    "member.removed",
    "google_ads.connected",
    "google_ads.accounts_updated",
    "google_ads.disconnected",
    "google_ads.data_deleted",
    "meta_ads.connected",
    "meta_ads.accounts_updated",
    "meta_ads.conversion_events_updated",
    "meta_ads.disconnected",
    "meta_ads.data_deleted",
    "shopify.connected",
    "shopify.updated",
    "shopify.disconnected",
    "shopify.data_deleted",
    "google_analytics.connected",
    "google_analytics.disconnected",
    "google_analytics.source_added",
    "google_analytics.source_removed",
    "search_console.connected",
    "search_console.disconnected",
    "search_console.source_added",
    "search_console.source_removed",
    "sync.requested",
    "sync.retried",
    "sync.history_paused",
    "sync.history_resumed",
    "report.exported",
    "report_branding.updated",
    "client_report.notes_updated",
    "targets.updated",
    "costs.updated",
    "goals.outcomes_updated",
    "fix.done",
    "fix.dismissed",
    "fix.restored",
    "billing.checkout_started",
    "billing.subscription_changed",
    "ai_connection.granted",
    "ai_connection.revoked",
}


async def record(
    session: AsyncSession,
    action: str,
    *,
    actor: uuid.UUID | None,
    workspace_id: uuid.UUID | None = None,
    organization_id: uuid.UUID | None = None,
    target: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    if action not in ACTIONS:
        raise ValueError(f"Unknown audit action: {action}")
    values = {
        "id": uuid.uuid4(),
        "workspace_id": workspace_id,
        "actor_user_id": actor,
        "action": action,
        "target": target,
        "details": details,
    }
    if organization_id is not None:
        await session.execute(
            insert(audit_events).values(organization_id=organization_id, **values)
        )
        return
    if workspace_id is None:
        raise ValueError("organization_id or workspace_id is required")
    cols = ["organization_id", *values]
    src = select(
        Workspace.organization_id,
        *(literal(v, type_=audit_events.c[k].type).label(k) for k, v in values.items()),
    ).where(Workspace.id == workspace_id)
    await session.execute(insert(audit_events).from_select(cols, src))


async def list_events(
    session: AsyncSession, organization_id: uuid.UUID, limit: int = 100
) -> list[dict[str, Any]]:
    """Newest first. Row Level Security returns nothing to non-admins."""
    rows = await session.execute(
        select(audit_events)
        .where(audit_events.c.organization_id == organization_id)
        .order_by(audit_events.c.occurred_at.desc())
        .limit(max(1, min(limit, 500)))
    )
    return [dict(r) for r in rows.mappings()]
