"""Agency overview: one row per client workspace the caller can read.

  GET /api/organizations/{id}/overview

Each row has the connection state, data freshness, month-to-date spend in the
client's own currency, one KPI chosen by the client's objective, and how many goals
are on track. Money is never summed across currencies: totals are grouped by
currency, and a client whose accounts mix currencies has no money total at all.
A KPI is never compared across objectives (a CPL next to a ROAS is just two rows).

Alerts are not computed here: the portal asks each client's insights lazily, so this
call stays fast however many clients there are.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from getmatics.auth.routes import current_user_id
from getmatics.billing import plans
from getmatics.db import tenant_session
from getmatics.integrations import service as integrations
from getmatics.metrics import goals, service
from getmatics.metrics import targets as targets_service
from getmatics.tenancy import permissions
from getmatics.tenancy.models import Organization, Workspace

router = APIRouter(prefix="/api", tags=["portfolio"])
UserId = Annotated[uuid.UUID, Depends(current_user_id)]

# The one figure that says most about each objective (month to date).
KPI_BY_OBJECTIVE: dict[str, tuple[str, str, str, bool]] = {
    # objective: (key, label, unit, higher_is_better)
    "sales": ("roas", "ROAS (Google-reported)", "ratio", True),
    "leads": ("cpl", "Cost per lead", "money", False),
    "traffic": ("cpc", "Cost per click", "money", False),
    "awareness": ("cpm", "Cost per 1,000 impressions", "money", False),
    "not_set": ("cpa", "Cost per conversion", "money", False),
}
# Goal line that carries the target for each KPI, when one is set.
_KPI_GOAL = {"roas": "target_roas", "cpl": "target_cpl", "cpc": "target_cpc", "cpa": "target_cpa"}


def _div(a: float | None, b: float | None, scale: float = 1.0) -> float | None:
    return a / b * scale if a is not None and b else None


def kpi(objective: str, prog: dict[str, Any]) -> dict[str, Any]:
    key, label, unit, higher = KPI_BY_OBJECTIVE.get(objective, KPI_BY_OBJECTIVE["not_set"])
    m = {k: (v or {}).get("current") for k, v in (prog.get("month") or {}).items()}
    reason = None
    if key == "roas":
        value = _div(m.get("conversions_value"), m.get("cost"))
    elif key == "cpl":
        leads = prog.get("leads")
        value = _div(m.get("cost"), leads)
        if not prog.get("outcomes_mapped"):
            reason = "Map conversion actions to count leads."
    elif key == "cpc":
        value = _div(m.get("cost"), m.get("clicks"))
    elif key == "cpm":
        value = _div(m.get("cost"), m.get("impressions"), 1000)
    else:
        value = _div(m.get("cost"), m.get("conversions"))
    goal = next((ln for ln in prog.get("lines", []) if ln["key"] == _KPI_GOAL.get(key)), None)
    return {
        "key": key,
        "label": label,
        "unit": unit,
        "higher_is_better": higher,
        "value": None if reason else value,
        "reason": reason,
        "target": goal["target"] if goal else None,
        "state": goal["state"] if goal else None,
    }


async def client_row(
    session, ws: Workspace, role: str | None, connection, plan: plans.Plan = plans.OFF
) -> dict[str, Any]:
    tg = await targets_service.get(session, ws.id)
    objective = tg["objective"]
    end = date.today() - timedelta(days=1)
    scope = await service.resolve(session, ws.id, end - timedelta(days=29), end)
    row: dict[str, Any] = {
        "id": ws.id,
        "name": ws.name,
        "role": role,
        "objective": objective,
        "connection": str(connection.value) if connection is not None else "not_connected",
        "accounts": len(scope.accounts),
        "currency": None,
        "mixed_currency": False,
        "spend": None,
        "spend_previous": None,
        "period": None,
        "kpi": None,
        "goals": {"on_track": 0, "at_risk": 0, "off_track": 0, "unavailable": 0, "no_data": 0},
        "last_synced_at": None,
        "data_to": None,
        "importing": False,
        "plan": plan.out(),
    }
    if not scope.accounts or plan.locked:
        return row
    prog = await goals.progress(session, scope)
    month = prog.get("month") or {}
    currencies = {a.currency for a in scope.accounts}
    row.update(
        currency=prog.get("currency"),
        mixed_currency=len(currencies) > 1,
        spend=(month.get("cost") or {}).get("current"),
        spend_previous=(month.get("cost") or {}).get("previous"),
        period=prog.get("period"),
        kpi=None if len(currencies) > 1 else kpi(objective, prog),
    )
    for line in prog.get("lines", []):
        row["goals"][line["state"]] += 1
    # Freshness is the stalest account's: one lagging account makes the client stale.
    accts = (await service.data_status(session, scope))["results"]
    synced = [a["last_synced_at"] for a in accts]
    data_to = [a["daily_data_to"] for a in accts]
    row["last_synced_at"] = None if None in synced else min(synced, default=None)
    row["data_to"] = None if None in data_to else min(data_to, default=None)
    row["importing"] = any(a["import_running"] for a in accts)
    return row


async def overview(session, user_id: uuid.UUID, organization_id: uuid.UUID) -> dict[str, Any]:
    org = await session.get(Organization, organization_id)
    workspaces = (
        await session.scalars(
            select(Workspace)
            .where(Workspace.organization_id == organization_id, Workspace.archived_at.is_(None))
            .order_by(Workspace.name)
        )
    ).all()
    if org is None and not workspaces:
        raise service.NotFound("organization")
    statuses = await integrations.workspace_statuses(session, [w.id for w in workspaces])
    states = await plans.for_workspaces([w.id for w in workspaces])
    rows = []
    for ws in workspaces:
        role = await permissions.workspace_role(session, ws.id)
        rows.append(
            await client_row(session, ws, role, statuses.get(ws.id), states.get(ws.id, plans.OFF))
        )
    by_currency: dict[str, dict[str, Any]] = {}
    for r in rows:
        if r["currency"] and not r["mixed_currency"] and r["spend"] is not None:
            t = by_currency.setdefault(
                r["currency"], {"currency": r["currency"], "spend": 0.0, "clients": 0}
            )
            t["spend"] += r["spend"]
            t["clients"] += 1
    return {
        "organization": {
            "id": organization_id,
            "name": org.name if org else None,
            "account_type": org.account_type if org else None,
            "can_manage": await integrations.is_org_admin(session, organization_id),
        },
        "clients": rows,
        "spend_by_currency": sorted(by_currency.values(), key=lambda t: -t["spend"]),
    }


@router.get("/organizations/{organization_id}/overview")
async def get_overview(organization_id: uuid.UUID, user_id: UserId):
    try:
        async with tenant_session(user_id) as s:
            return await overview(s, user_id, organization_id)
    except service.NotFound as exc:
        raise HTTPException(404, "Organization not found") from exc
