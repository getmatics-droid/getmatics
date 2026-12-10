"""Portal API for sync status, "Sync now" and report export.

GET  /api/workspaces/{id}/sync                     status per selected account
POST /api/workspaces/{id}/sync                     queue a sync now (owners, admins)
GET  /api/workspaces/{id}/reports                  reports that can be exported
GET  /api/workspaces/{id}/reports/{name}/export    CSV download
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func, select

from getmatics import audit
from getmatics.auth.routes import current_user_id
from getmatics.config import get_settings
from getmatics.db import system_session, tenant_session
from getmatics.integrations import service as integrations
from getmatics.integrations.models import AdAccount
from getmatics.integrations.routes import format_customer_id, parse_customer_id
from getmatics.sync import dates, export, planner
from getmatics.sync import tables as t
from getmatics.sync.reports import DAILY_REPORTS, ENTITY_REPORTS, MONTHLY_REPORTS, REPORTS

router = APIRouter(prefix="/api/workspaces/{workspace_id}", tags=["sync"])
UserId = Annotated[uuid.UUID, Depends(current_user_id)]


class ReportCoverage(BaseModel):
    report: str
    title: str
    first_date: date | None
    last_date: date | None
    last_synced_at: datetime | None


class AccountSync(BaseModel):
    customer_id: str
    name: str | None
    currency_code: str | None
    time_zone: str | None
    history_months: int
    state: Literal["waiting", "importing", "up_to_date", "attention"]
    progress: int  # percent of the requested daily history imported (campaign level)
    target_from: date
    data_from: date | None
    data_to: date | None
    last_synced_at: datetime | None
    queued: int
    running: int
    failed: int
    errors: list[str]
    reports: list[ReportCoverage]


class SyncStatus(BaseModel):
    workspace_id: uuid.UUID
    can_manage: bool
    operations_today: int
    operation_limit: int
    accounts: list[AccountSync]


async def _require_read(session, workspace_id: uuid.UUID) -> None:
    if not await integrations.can_read(session, workspace_id):
        raise HTTPException(404, "Workspace not found")


async def build_status(user_id: uuid.UUID, workspace_id: uuid.UUID) -> SyncStatus:
    async with tenant_session(user_id) as s:
        await _require_read(s, workspace_id)
        manage = await integrations.can_manage(s, workspace_id)
        accounts = (
            await s.scalars(
                select(AdAccount)
                .where(AdAccount.workspace_id == workspace_id, AdAccount.selected.is_(True))
                .order_by(AdAccount.name)
            )
        ).all()
        ids = [a.id for a in accounts]
        coverage = (
            (
                await s.execute(
                    select(t.data_coverage).where(t.data_coverage.c.ad_account_id.in_(ids))
                )
            )
            .mappings()
            .all()
        )
        counts = (
            await s.execute(
                select(t.sync_jobs.c.ad_account_id, t.sync_jobs.c.status, func.count())
                .where(
                    t.sync_jobs.c.ad_account_id.in_(ids),
                    t.sync_jobs.c.status.in_(["queued", "running", "failed"]),
                )
                .group_by(t.sync_jobs.c.ad_account_id, t.sync_jobs.c.status)
            )
        ).all()
        recent_errors = (
            await s.execute(
                select(t.sync_jobs.c.ad_account_id, t.sync_jobs.c.report, t.sync_jobs.c.last_error)
                .where(
                    t.sync_jobs.c.ad_account_id.in_(ids),
                    t.sync_jobs.c.status == "failed",
                )
                .order_by(t.sync_jobs.c.finished_at.desc())
                .limit(50)
            )
        ).all()
    async with system_session() as s:
        used = await s.scalar(
            select(t.api_usage.c.operations).where(t.api_usage.c.day == datetime.now(UTC).date())
        )

    out = []
    for a in accounts:
        cov = {c["report"]: c for c in coverage if c["ad_account_id"] == a.id}
        n = {status: cnt for acc, status, cnt in counts if acc == a.id}
        errors = list(
            dict.fromkeys(
                f"{REPORTS[r].title if r in REPORTS else r}: {e}"
                for acc, r, e in recent_errors
                if acc == a.id and e
            )
        )[:5]
        today = dates.account_today(a.time_zone)
        target = dates.daily_start(today, a.history_months)
        main = cov.get("campaign_daily")
        progress = 0
        if main:
            wanted = (today - target).days + 1
            have = (min(main["last_date"], today) - max(main["first_date"], target)).days + 1
            progress = max(0, min(100, round(100 * have / wanted)))
        busy = n.get("queued", 0) + n.get("running", 0)
        if n.get("failed"):
            state = "attention"
        elif busy and not main:
            state = "waiting"
        elif busy:
            state = "importing"
        else:
            state = "up_to_date" if main else "waiting"
        synced = [c["last_synced_at"] for c in cov.values()]
        out.append(
            AccountSync(
                customer_id=format_customer_id(a.customer_id) or "",
                name=a.name,
                currency_code=a.currency_code,
                time_zone=a.time_zone,
                history_months=a.history_months,
                state=state,
                progress=progress,
                target_from=target,
                data_from=main["first_date"] if main else None,
                data_to=main["last_date"] if main else None,
                last_synced_at=max(synced) if synced else None,
                queued=n.get("queued", 0),
                running=n.get("running", 0),
                failed=n.get("failed", 0),
                errors=errors,
                reports=[
                    ReportCoverage(
                        report=r.name,
                        title=r.title,
                        first_date=cov[r.name]["first_date"] if r.name in cov else None,
                        last_date=cov[r.name]["last_date"] if r.name in cov else None,
                        last_synced_at=cov[r.name]["last_synced_at"] if r.name in cov else None,
                    )
                    for r in [*DAILY_REPORTS, *MONTHLY_REPORTS]
                ],
            )
        )
    return SyncStatus(
        workspace_id=workspace_id,
        can_manage=manage,
        operations_today=used or 0,
        operation_limit=get_settings().google_ads_daily_operation_limit,
        accounts=out,
    )


@router.get("/sync", response_model=SyncStatus)
async def sync_status(workspace_id: uuid.UUID, user_id: UserId) -> SyncStatus:
    return await build_status(user_id, workspace_id)


@router.post("/sync", response_model=SyncStatus)
async def sync_now(workspace_id: uuid.UUID, user_id: UserId) -> SyncStatus:
    async with tenant_session(user_id) as s:
        try:
            await integrations.require_manage(s, workspace_id)
            await audit.record(s, "sync.requested", actor=user_id, workspace_id=workspace_id)
        except integrations.NotFound as exc:
            raise HTTPException(404, "Workspace not found") from exc
        except integrations.Forbidden as exc:
            raise HTTPException(403, str(exc)) from exc
    await planner.plan("manual", workspace_id=workspace_id)
    return await build_status(user_id, workspace_id)


class ReportInfo(BaseModel):
    name: str
    title: str
    kind: Literal["entity", "daily", "monthly"]


@router.get("/reports", response_model=list[ReportInfo])
async def list_reports(workspace_id: uuid.UUID, user_id: UserId) -> list[ReportInfo]:
    async with tenant_session(user_id) as s:
        await _require_read(s, workspace_id)
    return [
        ReportInfo(name=r.name, title=r.title, kind=r.kind)
        for r in [*DAILY_REPORTS, *MONTHLY_REPORTS, *ENTITY_REPORTS]
    ]


@router.get("/reports/{report}/export")
async def export_report(
    workspace_id: uuid.UUID,
    report: str,
    user_id: UserId,
    start: Annotated[date | None, Query()] = None,
    end: Annotated[date | None, Query()] = None,
    account: Annotated[str | None, Query()] = None,
):
    if report not in REPORTS:
        raise HTTPException(404, "Unknown report")
    if start and end and start > end:
        raise HTTPException(422, "Start date is after end date")
    customer_id = parse_customer_id(account) if account else None
    async with tenant_session(user_id) as s:
        await _require_read(s, workspace_id)
        rows = await export.export_rows(s, workspace_id, report, start, end, customer_id)
        await audit.record(
            s,
            "report.exported",
            actor=user_id,
            workspace_id=workspace_id,
            target=report,
            details={
                "start": str(start) if start else None,
                "end": str(end) if end else None,
                "account": account,
                "rows": len(rows),
            },
        )
    r = REPORTS[report]
    parts = [r.title.lower().replace(" ", "-").replace("(", "").replace(")", "")]
    if r.kind != "entity":
        parts += [str(start or "all"), str(end or "latest")]
    filename = "_".join(parts) + ".csv"
    return StreamingResponse(
        export.to_csv(rows, ["no rows for this selection"]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
