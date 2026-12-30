"""Portal API for sync status, "Sync now" and report export.

GET  /api/workspaces/{id}/sync                     status per selected account
POST /api/workspaces/{id}/sync                     queue a sync now (owners, admins)
POST /api/workspaces/{id}/sync/jobs/{job}/retry    retry a failed import (owners, admins)
POST /api/workspaces/{id}/sync/history             pause or resume history (owners, admins)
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
from sqlalchemy import func, or_, select, update

from getmatics import audit
from getmatics.auth.routes import current_user_id
from getmatics.billing import plans
from getmatics.config import get_settings
from getmatics.db import system_session, tenant_session
from getmatics.integrations import service as integrations
from getmatics.integrations.models import (
    GOOGLE_ADS_PROVIDER,
    META_ADS_PROVIDER,
    PLATFORM_NAMES,
    AdAccount,
    Integration,
)
from getmatics.integrations.routes import format_customer_id, parse_customer_id
from getmatics.sync import export, planner, status
from getmatics.sync import tables as t
from getmatics.sync.reports import DAILY_REPORTS, ENTITY_REPORTS, MONTHLY_REPORTS, REPORTS
from getmatics.tenancy import permissions

router = APIRouter(prefix="/api/workspaces/{workspace_id}", tags=["sync"])
UserId = Annotated[uuid.UUID, Depends(current_user_id)]


class ReportCoverage(BaseModel):
    report: str
    title: str
    kind: str
    applies: bool
    requested_from: date
    first_date: date | None
    last_date: date | None
    last_synced_at: datetime | None
    state: Literal[
        "complete", "importing", "incomplete", "paused", "failed", "waiting", "not_applicable"
    ]


class LineState(BaseModel):
    state: str
    detail: str


class HistoryState(LineState):
    paused: bool
    complete_reports: int
    applicable_reports: int


class FailedJob(BaseModel):
    id: uuid.UUID
    report: str
    title: str
    kind: str
    date_from: date
    date_to: date
    finished_at: datetime | None
    error: str | None


class AccountSync(BaseModel):
    customer_id: str
    platform: str = GOOGLE_ADS_PROVIDER
    name: str | None
    currency_code: str | None
    time_zone: str | None
    history_months: int
    # attention | waiting | importing | partial | up_to_date (see sync/status.py)
    state: Literal["waiting", "importing", "partial", "up_to_date", "attention"]
    recent: LineState
    history: HistoryState
    progress: int  # percent of the requested daily history imported (campaign level)
    target_from: date
    data_from: date | None
    data_to: date | None
    last_synced_at: datetime | None
    # Most recent import attempt (finished, failed or running), last 30 days.
    last_attempt_at: datetime | None = None
    queued: int
    running: int
    failed: int  # unresolved failed jobs
    errors: list[str]
    failed_jobs: list[FailedJob]
    reports: list[ReportCoverage]


class Summary(BaseModel):
    state: str
    importing: bool
    message: str


class SyncStatus(BaseModel):
    workspace_id: uuid.UUID
    can_manage: bool
    connection: str | None
    summary: Summary
    operations_today: int
    operation_limit: int
    # When the scheduler next refreshes recent data (None: not scheduled yet).
    next_run_at: datetime | None = None
    accounts: list[AccountSync]


async def _require_read(session, workspace_id: uuid.UUID) -> None:
    if not await integrations.can_read(session, workspace_id):
        raise HTTPException(404, "Workspace not found")


async def build_status(user_id: uuid.UUID, workspace_id: uuid.UUID) -> SyncStatus:
    now = datetime.now(UTC)
    plan = await plans.for_workspace(workspace_id)
    async with tenant_session(user_id) as s:
        await _require_read(s, workspace_id)
        manage = await integrations.can_manage(s, workspace_id)
        connection = await integrations.workspace_status(s, workspace_id)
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
        j = t.sync_jobs.c
        job_rows = (
            (
                await s.execute(
                    select(
                        j.id,
                        j.ad_account_id,
                        j.report,
                        j.kind,
                        j.status,
                        j.date_from,
                        j.date_to,
                        j.created_at,
                        j.finished_at,
                        j.last_error,
                    ).where(
                        j.ad_account_id.in_(ids),
                        or_(
                            j.status.in_(["queued", "running"]),
                            j.created_at >= now - status.FAILED_LOOKBACK,
                        ),
                    )
                )
            )
            .mappings()
            .all()
        )
        login_status = dict(
            (
                await s.execute(
                    select(Integration.id, Integration.status).where(
                        Integration.id.in_({a.integration_id for a in accounts})
                    )
                )
            ).all()
        )
        channel_rows = (
            await s.execute(
                select(t.campaigns.c.ad_account_id, t.campaigns.c.channel_type)
                .where(t.campaigns.c.ad_account_id.in_(ids))
                .distinct()
            )
        ).all()
    async with system_session() as s:
        used = await s.scalar(
            select(t.api_usage.c.operations).where(t.api_usage.c.day == now.date())
        )
        planned = dict(
            (
                await s.execute(select(t.sync_schedule.c.mode, t.sync_schedule.c.last_planned_at))
            ).all()
        )
    next_run = min(
        (
            planned[m] + planner.MODES[m].every
            for m in planner.SCHEDULED
            if planned.get(m) is not None
        ),
        default=None,
    )

    conn = str(connection.value) if connection is not None else None
    out = []
    for a in accounts:
        cov = {c["report"]: c for c in coverage if c["ad_account_id"] == a.id}
        jobs = [
            status.Job(**{k: r[k] for k in r.keys() if k != "ad_account_id"})
            for r in job_rows
            if r["ad_account_id"] == a.id
        ]
        own = login_status.get(a.integration_id)
        cat = planner.catalogue(a.platform)
        st = status.account_status(
            history_months=a.history_months,
            # Free and locked workspaces import no older history until they are on Pro.
            history_paused=a.history_paused or not plan.full,
            time_zone=a.time_zone,
            accessible=a.accessible,
            connection=str(own.value) if own is not None else conn,
            report_list=[*cat.daily, *cat.monthly],
            platform_name=PLATFORM_NAMES.get(a.platform, "Google").split()[0],
            channels={c for acc, c in channel_rows if acc == a.id and c},
            coverage=cov,
            jobs=jobs,
            now=now,
        )
        main = cov.get("campaign_daily")
        synced = [c["last_synced_at"] for c in cov.values()]
        out.append(
            AccountSync(
                customer_id=format_customer_id(a.customer_id, a.platform) or "",
                platform=a.platform,
                name=a.name,
                currency_code=a.currency_code,
                time_zone=a.time_zone,
                history_months=a.history_months,
                state=st["state"],
                recent=LineState(**st["recent"]),
                history=HistoryState(**st["history"]),
                progress=st["progress"],
                target_from=st["target_from"],
                data_from=main["first_date"] if main else None,
                data_to=main["last_date"] if main else None,
                last_synced_at=max(synced) if synced else None,
                last_attempt_at=max(
                    (x.finished_at or x.created_at for x in jobs if x.status != "queued"),
                    default=None,
                ),
                queued=sum(1 for x in jobs if x.status == "queued"),
                running=sum(1 for x in jobs if x.status == "running"),
                failed=len(st["failed_jobs"]),
                errors=list(
                    dict.fromkeys(
                        f"{f['title']}: {f['error']}" for f in st["failed_jobs"] if f["error"]
                    )
                )[:5],
                failed_jobs=[FailedJob(**f) for f in st["failed_jobs"]],
                reports=[ReportCoverage(**r) for r in st["reports"]],
            )
        )
    return SyncStatus(
        workspace_id=workspace_id,
        can_manage=manage,
        connection=conn,
        summary=Summary(**status.summarize([{"state": x.state} for x in out])),
        operations_today=used or 0,
        operation_limit=get_settings().google_ads_daily_operation_limit,
        next_run_at=next_run if accounts else None,
        accounts=out,
    )


async def _require_manage(s, workspace_id: uuid.UUID) -> None:
    try:
        await integrations.require_manage(s, workspace_id)
    except integrations.NotFound as exc:
        raise HTTPException(404, "Workspace not found") from exc
    except integrations.Forbidden as exc:
        raise HTTPException(403, "Only owners, admins and managers can manage imports") from exc


@router.post("/sync/jobs/{job_id}/retry", response_model=SyncStatus)
async def retry_job(workspace_id: uuid.UUID, job_id: uuid.UUID, user_id: UserId) -> SyncStatus:
    """Queue a failed import again (same report and dates)."""
    async with tenant_session(user_id) as s:
        await _require_manage(s, workspace_id)
        job = (
            (
                await s.execute(
                    select(t.sync_jobs).where(
                        t.sync_jobs.c.id == job_id,
                        t.sync_jobs.c.workspace_id == workspace_id,
                        t.sync_jobs.c.status == "failed",
                    )
                )
            )
            .mappings()
            .first()
        )
        if job is None:
            raise HTTPException(404, "No failed import with that id")
        await audit.record(
            s,
            "sync.retried",
            actor=user_id,
            workspace_id=workspace_id,
            target=job["report"],
            details={"from": str(job["date_from"]), "to": str(job["date_to"])},
        )
    async with system_session() as s:
        account = await s.get(AdAccount, job["ad_account_id"])
        report = (
            planner.report_named(account.platform, job["report"]) if account is not None else None
        )
        if account is not None and report is not None:
            await planner.enqueue(s, account, report, job["kind"], job["date_from"], job["date_to"])
    return await build_status(user_id, workspace_id)


class HistoryChange(BaseModel):
    account: str
    paused: bool


@router.post("/sync/history", response_model=SyncStatus)
async def pause_history(
    workspace_id: uuid.UUID, body: HistoryChange, user_id: UserId
) -> SyncStatus:
    """Pause (cancel queued history jobs) or resume an account's historical import."""
    if not body.paused and not (await plans.for_workspace(workspace_id)).full:
        raise HTTPException(402, "Importing older history is part of the Pro plan.")
    async with tenant_session(user_id) as s:
        await _require_manage(s, workspace_id)
        account_id = await s.scalar(
            select(AdAccount.id).where(
                AdAccount.workspace_id == workspace_id,
                AdAccount.customer_id == parse_customer_id(body.account, META_ADS_PROVIDER),
                AdAccount.selected.is_(True),
            )
        )
        if account_id is None:
            raise HTTPException(404, "Ad account not found")
        await audit.record(
            s,
            "sync.history_paused" if body.paused else "sync.history_resumed",
            actor=user_id,
            workspace_id=workspace_id,
            target=body.account,
        )
    async with system_session() as s:
        account = await s.get(AdAccount, account_id)
        account.history_paused = body.paused
        await s.flush()
        if body.paused:
            await s.execute(
                update(t.sync_jobs)
                .where(
                    t.sync_jobs.c.ad_account_id == account_id,
                    t.sync_jobs.c.kind.in_(status.HISTORY_KINDS),
                    t.sync_jobs.c.status == "queued",
                )
                .values(
                    status="cancelled",
                    last_error="History import paused",
                    finished_at=func.now(),
                )
            )
        else:
            await planner.queue_history(s, account)
    return await build_status(user_id, workspace_id)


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


@router.get(
    "/reports/{report}/export", dependencies=[Depends(plans.require_pro("Downloading reports"))]
)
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
    customer_id = parse_customer_id(account, META_ADS_PROVIDER) if account else None
    async with tenant_session(user_id) as s:
        await _require_read(s, workspace_id)
        if not permissions.can(await permissions.workspace_role(s, workspace_id), "export"):
            raise HTTPException(403, "Your role can view reports but not download them")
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
