"""Google Ads connections: store the credential, discover accounts, keep each
organization's account catalog up to date, and place accounts in workspaces.

A Google login is connected once per organization (``Integration``). The accounts it
reaches are the organization's catalog (``AdAccount`` rows). Each account belongs to
at most one workspace at a time; moving it carries its imported history along.

Meta logins are different: each belongs to the workspace it was connected in, and its
accounts are offered in that workspace only (``per_workspace``). An account already
imported in another workspace can still be moved, to this workspace's own login.

Permission checks run in tenant sessions (Row Level Security applies). Credentials,
catalog refreshes and moves run in system sessions, after those checks.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import delete, func, select, text, true, update
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.db import system_session
from getmatics.integrations import crypto
from getmatics.integrations.google_ads.discovery import discover_accounts
from getmatics.integrations.google_ads.gateway import (
    GoogleAdsApiError,
    GoogleAdsGateway,
    GoogleError,
    ReconnectNeeded,
    TokenGrant,
)
from getmatics.integrations.models import (
    DEMO_PROVIDER,
    MAX_HISTORY_MONTHS,
    MAX_META_HISTORY_MONTHS,
    META_ADS_PROVIDER,
    PLATFORM_NAMES,
    AdAccount,
    Integration,
    IntegrationCredential,
    IntegrationStatus,
)
from getmatics.tenancy.models import Base, Workspace

log = logging.getLogger(__name__)

GOOGLE_ADS = "google_ads"
META_ADS = META_ADS_PROVIDER


def login_providers(platform: str) -> tuple[str, ...]:
    """Integration providers whose logins reach accounts on this ad platform."""
    # Sample-data logins (getmatics.demo_data) show like a Google login.
    return (GOOGLE_ADS, DEMO_PROVIDER) if platform == GOOGLE_ADS else (platform,)


def per_workspace(platform: str) -> bool:
    """Whether each workspace has its own logins (True) or the organization's
    workspaces share them (False)."""
    return platform == META_ADS


def max_history_months(platform: str) -> int:
    return MAX_META_HISTORY_MONTHS if platform == META_ADS else MAX_HISTORY_MONTHS


# Worst first: the state a workspace shows when its accounts use several logins.
_SEVERITY = {
    IntegrationStatus.NEEDS_RECONNECT: 0,
    IntegrationStatus.ERROR: 1,
    IntegrationStatus.DISCONNECTED: 2,
    IntegrationStatus.CONNECTED: 3,
}


class NotFound(Exception):
    pass


class Forbidden(Exception):
    pass


class InvalidSelection(ValueError):
    pass


class InOtherWorkspace(InvalidSelection):
    """The account belongs to another workspace; the caller must confirm a move."""


async def can_read(session: AsyncSession, workspace_id: uuid.UUID) -> bool:
    return bool(
        await session.scalar(text("SELECT app_can_read_workspace(:ws)"), {"ws": workspace_id})
    )


async def can_manage(session: AsyncSession, workspace_id: uuid.UUID) -> bool:
    return bool(
        await session.scalar(text("SELECT app_can_manage_workspace(:ws)"), {"ws": workspace_id})
    )


async def is_org_admin(session: AsyncSession, organization_id: uuid.UUID) -> bool:
    return bool(
        await session.scalar(text("SELECT app_is_org_admin(:org)"), {"org": organization_id})
    )


async def require_manage(session: AsyncSession, workspace_id: uuid.UUID) -> None:
    if not await can_read(session, workspace_id):
        raise NotFound("workspace")
    if not await can_manage(session, workspace_id):
        raise Forbidden("Only owners, admins and managers can manage ad platform connections")


async def organization_of(session: AsyncSession, workspace_id: uuid.UUID) -> uuid.UUID:
    org = await session.scalar(
        select(Workspace.organization_id).where(Workspace.id == workspace_id)
    )
    if org is None:
        raise NotFound("workspace")
    return org


def worst(statuses) -> IntegrationStatus | None:
    found = [s for s in statuses if s is not None]
    return min(found, key=lambda s: _SEVERITY[s]) if found else None


def best(statuses) -> IntegrationStatus | None:
    found = [s for s in statuses if s is not None]
    return max(found, key=lambda s: _SEVERITY[s]) if found else None


async def workspace_statuses(
    session: AsyncSession, workspace_ids: list[uuid.UUID] | None = None
) -> dict[uuid.UUID, IntegrationStatus]:
    """Ad platform connection state per workspace (Google Ads and Meta Ads together):
    the worst state among the logins its selected accounts use; with none selected,
    the best state among the logins it can pick accounts from (its organization's
    Google logins and its own Meta logins)."""
    used: dict[uuid.UUID, list[IntegrationStatus]] = {}
    stmt = (
        select(AdAccount.workspace_id, Integration.status)
        .join(Integration, Integration.id == AdAccount.integration_id)
        .where(AdAccount.selected.is_(True))
    )
    if workspace_ids is not None:
        stmt = stmt.where(AdAccount.workspace_id.in_(workspace_ids))
    for ws, status in (await session.execute(stmt)).all():
        used.setdefault(ws, []).append(status)

    # Keyed by workspace for its own logins, by organization for shared ones.
    available: dict[uuid.UUID, list[IntegrationStatus]] = {}
    for owner, status in (
        await session.execute(
            select(
                func.coalesce(Integration.workspace_id, Integration.organization_id),
                Integration.status,
            ).where(Integration.provider.in_((GOOGLE_ADS, META_ADS)))
        )
    ).all():
        available.setdefault(owner, []).append(status)

    ws_stmt = select(Workspace.id, Workspace.organization_id)
    if workspace_ids is not None:
        ws_stmt = ws_stmt.where(Workspace.id.in_(workspace_ids))
    out: dict[uuid.UUID, IntegrationStatus] = {}
    for ws, org in (await session.execute(ws_stmt)).all():
        if ws in used:
            status = worst(used[ws])
        else:
            status = best(available.get(org, []) + available.get(ws, []))
        if status is not None:
            out[ws] = status
    return out


async def workspace_status(
    session: AsyncSession, workspace_id: uuid.UUID
) -> IntegrationStatus | None:
    return (await workspace_statuses(session, [workspace_id])).get(workspace_id)


async def accounts_status(
    session: AsyncSession, account_ids: list[uuid.UUID]
) -> IntegrationStatus | None:
    """The worst state among the logins these ad accounts use."""
    stmt = (
        select(Integration.status)
        .join(AdAccount, Integration.id == AdAccount.integration_id)
        .where(AdAccount.id.in_(account_ids))
    )
    return worst((await session.scalars(stmt)).all())


# --- Reading -----------------------------------------------------------------


@dataclass
class AccountView:
    """One ad account as a workspace sees it (rows for the same account merged)."""

    account: AdAccount
    here: bool  # the account is in this workspace (selected or not)
    other_workspace_id: uuid.UUID | None = None  # where it is otherwise
    other_selected: bool = False
    also_selected_in: list[uuid.UUID] = field(default_factory=list)  # duplicates


@dataclass
class WorkspaceConnection:
    organization_id: uuid.UUID
    status: IntegrationStatus | None
    primary: Integration | None
    integrations: list[Integration]
    accounts: list[AccountView]
    can_manage_ids: set[uuid.UUID]  # logins this user may refresh or disconnect
    workspace_names: dict[uuid.UUID, str]


def _pick(rows: list[AdAccount], workspace_id: uuid.UUID, own_logins: bool) -> AccountView:
    here = [r for r in rows if r.workspace_id == workspace_id]
    elsewhere = [r for r in rows if r.workspace_id not in (None, workspace_id)]
    active_elsewhere = [r for r in elsewhere if r.selected]
    if here:
        row = max(here, key=lambda r: (r.selected, r.accessible))
        view = AccountView(account=row, here=True)
        if row.selected:
            view.also_selected_in = sorted({r.workspace_id for r in active_elsewhere})
        elif active_elsewhere:
            view.other_workspace_id = active_elsewhere[0].workspace_id
            view.other_selected = True
        return view
    catalog = [r for r in rows if r.workspace_id is None]
    if active_elsewhere:
        row = active_elsewhere[0]
        return AccountView(
            # With its own logins, a workspace sees its login's entry, not the other row.
            account=catalog[0] if own_logins else row,
            here=False,
            other_workspace_id=row.workspace_id,
            other_selected=True,
        )
    if catalog:
        return AccountView(account=max(catalog, key=lambda r: r.accessible), here=False)
    row = elsewhere[0]
    return AccountView(account=row, here=False, other_workspace_id=row.workspace_id)


async def get_connection(
    session: AsyncSession, user_id: uuid.UUID, workspace_id: uuid.UUID, platform: str = GOOGLE_ADS
) -> WorkspaceConnection:
    if not await can_read(session, workspace_id):
        raise NotFound("workspace")
    org = await organization_of(session, workspace_id)
    own_logins = per_workspace(platform)
    integrations = list(
        (
            await session.scalars(
                select(Integration)
                .where(
                    Integration.organization_id == org,
                    Integration.provider.in_(login_providers(platform)),
                    Integration.workspace_id == workspace_id if own_logins else true(),
                )
                .order_by(Integration.connected_at.desc().nulls_last())
            )
        ).all()
    )
    rows = (
        await session.scalars(
            select(AdAccount)
            .where(AdAccount.organization_id == org, AdAccount.platform == platform)
            .order_by(AdAccount.accessible.desc(), AdAccount.level, AdAccount.name)
        )
    ).all()
    if own_logins:
        # Only accounts this workspace's logins reach, plus where else those are imported.
        logins = {i.id for i in integrations}
        reached = {r.customer_id for r in rows if r.integration_id in logins}
        rows = [
            r
            for r in rows
            if r.integration_id in logins
            or (r.customer_id in reached and r.workspace_id not in (None, workspace_id))
        ]
    grouped: dict[int, list[AdAccount]] = {}
    for r in rows:
        grouped.setdefault(r.customer_id, []).append(r)
    views = [_pick(g, workspace_id, own_logins) for g in grouped.values()]

    admin = await is_org_admin(session, org)
    manageable = {i.id for i in integrations if admin or i.connected_by == user_id}
    by_id = {i.id: i for i in integrations}
    used = [by_id[v.account.integration_id] for v in views if v.here and v.account.selected]
    if used:
        primary = min(used, key=lambda i: _SEVERITY[i.status])
        status = primary.status
    else:
        visible = [by_id[i] for i in {v.account.integration_id for v in views}] or integrations
        primary = max(visible, key=lambda i: _SEVERITY[i.status], default=None)
        status = primary.status if primary else None
    names = dict(
        (
            await session.execute(
                select(Workspace.id, Workspace.name).where(Workspace.organization_id == org)
            )
        ).all()
    )
    return WorkspaceConnection(
        organization_id=org,
        status=status,
        primary=primary,
        integrations=integrations,
        accounts=views,
        can_manage_ids=manageable,
        workspace_names=names,
    )


# --- Connecting ---------------------------------------------------------------


async def save_grant(
    session: AsyncSession, user_id: uuid.UUID, workspace_id: uuid.UUID, grant: TokenGrant
) -> uuid.UUID:
    """Record that this user connected (or reconnected) a Google login for the
    workspace's organization and store its credential. ``session`` is the user's
    tenant session, used for the permission check."""
    await require_manage(session, workspace_id)
    org = await organization_of(session, workspace_id)
    now = datetime.now(UTC)
    ciphertext = crypto.encrypt(grant.refresh_token)
    async with system_session() as sys:
        integration = None
        if grant.email:
            integration = await sys.scalar(
                select(Integration).where(
                    Integration.organization_id == org,
                    Integration.provider == GOOGLE_ADS,
                    func.lower(Integration.external_user_email) == grant.email.lower(),
                )
            )
        if integration is None:
            integration = Integration(id=uuid.uuid4(), organization_id=org, provider=GOOGLE_ADS)
            sys.add(integration)
        integration.status = IntegrationStatus.CONNECTED
        integration.external_user_email = grant.email
        integration.connected_by = user_id
        integration.connected_at = now
        integration.last_error = None
        await sys.flush()
        credential = await sys.get(IntegrationCredential, integration.id)
        if credential is None:
            credential = IntegrationCredential(integration_id=integration.id, organization_id=org)
            sys.add(credential)
        credential.refresh_token_encrypted = ciphertext
        credential.scopes = " ".join(sorted(grant.scopes))
        return integration.id


async def _load_refresh_token(integration_id: uuid.UUID) -> tuple[Integration, str] | None:
    async with system_session() as sys:
        row = (
            await sys.execute(
                select(Integration, IntegrationCredential)
                .join(IntegrationCredential, IntegrationCredential.integration_id == Integration.id)
                .where(Integration.id == integration_id)
            )
        ).first()
    if row is None:
        return None
    integration, credential = row
    return integration, crypto.decrypt(credential.refresh_token_encrypted)


@dataclass
class RefreshOutcome:
    status: IntegrationStatus
    message: str | None
    account_count: int


async def refresh_accounts(gateway: GoogleAdsGateway, integration_id: uuid.UUID) -> RefreshOutcome:
    """Re-read a login's account list from Google and update the catalog.

    Call only after a permission check (it runs as system)."""
    loaded = await _load_refresh_token(integration_id)
    if loaded is None:
        raise NotFound("google ads connection")
    integration, refresh_token = loaded

    status, message = IntegrationStatus.CONNECTED, None
    result = None
    try:
        access_token = await gateway.access_token(refresh_token)
        result = await discover_accounts(gateway, access_token)
    except ReconnectNeeded as exc:
        status, message = IntegrationStatus.NEEDS_RECONNECT, str(exc)
    except GoogleAdsApiError as exc:
        status, message = IntegrationStatus.ERROR, str(exc)
    except GoogleError as exc:
        # Temporary (network, Google outage): keep the status, report the error.
        status, message = integration.status, str(exc)

    now = datetime.now(UTC)
    count = 0
    async with system_session() as sys:
        row = await sys.get(Integration, integration.id)
        assert row is not None
        row.status = status
        row.last_error = message
        if result is not None:
            row.accounts_refreshed_at = now
            existing: dict[int, list[AdAccount]] = {}
            for a in (
                await sys.scalars(select(AdAccount).where(AdAccount.integration_id == row.id))
            ).all():
                existing.setdefault(a.customer_id, []).append(a)
            seen = set()
            for found in result.accounts:
                seen.add(found.customer_id)
                accounts = existing.get(found.customer_id)
                if not accounts:
                    accounts = [
                        AdAccount(
                            id=uuid.uuid4(),
                            organization_id=row.organization_id,
                            workspace_id=None,
                            integration_id=row.id,
                            customer_id=found.customer_id,
                            selected=False,
                        )
                    ]
                    sys.add(accounts[0])
                for account in accounts:
                    account.login_customer_id = found.login_customer_id
                    account.manager_customer_id = found.manager_customer_id
                    account.name = found.name
                    account.currency_code = found.currency_code
                    account.time_zone = found.time_zone
                    account.is_manager = found.is_manager
                    account.is_test_account = found.is_test_account
                    account.google_status = found.google_status
                    account.level = found.level
                    account.accessible = True
                    if found.is_manager:
                        account.selected = False
            for customer_id, accounts in existing.items():
                if customer_id not in seen:
                    for account in accounts:
                        account.accessible = False
                        account.selected = False
            count = len(result.accounts)
            if result.skipped and not result.accounts:
                row.last_error = "; ".join(sorted(set(result.skipped.values())))
    log.info(
        "google ads accounts refreshed",
        extra={"integration_id": str(integration_id), "status": status.value, "accounts": count},
    )
    return RefreshOutcome(status=status, message=message, account_count=count)


async def refreshable(
    session: AsyncSession, user_id: uuid.UUID, workspace_id: uuid.UUID, platform: str = GOOGLE_ADS
) -> list[uuid.UUID]:
    """Logins a workspace manager may refresh from the workspace: the ones its
    accounts use, plus the ones this user may manage. Requires manage rights."""
    await require_manage(session, workspace_id)
    conn = await get_connection(session, user_id, workspace_id, platform)
    ids = {v.account.integration_id for v in conn.accounts if v.here} | conn.can_manage_ids
    return [
        i.id
        for i in conn.integrations
        if i.id in ids and i.status != IntegrationStatus.DISCONNECTED
    ]


# --- Placing accounts in workspaces ------------------------------------------------


@dataclass(frozen=True)
class AccountChoice:
    customer_id: int
    selected: bool
    history_months: int
    move: bool = False  # confirmed: take it (and its history) from another workspace


def _owned_tables():
    """Tables whose rows belong to one ad account and carry its workspace id."""
    import getmatics.metrics.goals  # noqa: F401  (registers conversion_outcomes)
    import getmatics.sync.tables  # noqa: F401  (registers the data tables)

    return [
        tbl
        for tbl in Base.metadata.sorted_tables
        if tbl.name != "ad_accounts" and {"workspace_id", "ad_account_id"} <= set(tbl.c.keys())
    ]


async def _move(
    sys: AsyncSession,
    account_id: uuid.UUID,
    workspace_id: uuid.UUID,
    login_id: uuid.UUID | None,
) -> None:
    """Give an account and its history to another workspace. ``login_id``: that
    workspace's own login, which imports it from now on (None: the login is shared)."""
    for tbl in _owned_tables():
        await sys.execute(
            update(tbl).where(tbl.c.ad_account_id == account_id).values(workspace_id=workspace_id)
        )
    account = await sys.get_one(AdAccount, account_id)
    if login_id is not None and login_id != account.integration_id:
        # The login it leaves still reaches it: keep it listed there, unassigned.
        details = {
            c: getattr(account, c)
            for c in (
                "organization_id integration_id platform customer_id login_customer_id "
                "manager_customer_id manager_name name currency_code time_zone is_manager "
                "is_test_account google_status level accessible"
            ).split()
        }
        account.integration_id = login_id
        account.workspace_id = workspace_id
        await sys.flush()
        listed = await sys.scalar(
            select(AdAccount.id)
            .where(
                AdAccount.integration_id == details["integration_id"],
                AdAccount.customer_id == account.customer_id,
            )
            .limit(1)
        )
        if listed is None:
            sys.add(AdAccount(id=uuid.uuid4(), workspace_id=None, selected=False, **details))
    else:
        account.workspace_id = workspace_id
    await sys.flush()


@dataclass
class _Plan:
    assign: list[tuple[uuid.UUID, int]] = field(default_factory=list)  # catalog row -> here
    select: list[tuple[uuid.UUID, bool, int]] = field(default_factory=list)  # row here
    # (row elsewhere, months, this workspace's row it replaces, this workspace's login)
    move: list[tuple[uuid.UUID, int, uuid.UUID | None, uuid.UUID | None]] = field(
        default_factory=list
    )
    unselect: list[uuid.UUID] = field(default_factory=list)  # rows in other workspaces


async def update_selection(
    session: AsyncSession,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    choices: list[AccountChoice],
    platform: str = GOOGLE_ADS,
) -> list[str]:
    """Apply a workspace's account choices. Returns the names of accounts moved in."""
    await require_manage(session, workspace_id)
    conn = await get_connection(session, user_id, workspace_id, platform)
    by_id = {v.account.customer_id: v for v in conn.accounts}
    status = {i.id: i.status for i in conn.integrations}
    rows_by_customer: dict[int, list[AdAccount]] = {}
    for r in (
        await session.scalars(
            select(AdAccount).where(
                AdAccount.organization_id == conn.organization_id, AdAccount.platform == platform
            )
        )
    ).all():
        rows_by_customer.setdefault(r.customer_id, []).append(r)

    plan = _Plan()
    moved: list[str] = []
    for choice in choices:
        view = by_id.get(choice.customer_id)
        if view is None:
            raise InvalidSelection(f"Unknown account {choice.customer_id}")
        account = view.account
        label = account.name or str(choice.customer_id)
        limit = max_history_months(platform)
        if not 1 <= choice.history_months <= limit:
            raise InvalidSelection(f"History must be 1 to {limit} months")
        if not choice.selected:
            if view.here:
                plan.select.append((account.id, False, choice.history_months))
            continue
        if account.is_manager:
            raise InvalidSelection("Manager accounts have no ads of their own; pick its clients")
        if not account.accessible:
            raise InvalidSelection(f"Account {choice.customer_id} is no longer accessible")
        if status.get(account.integration_id) == IntegrationStatus.DISCONNECTED:
            raise InvalidSelection(
                f"The {PLATFORM_NAMES[platform]} login for {label} is disconnected; reconnect it"
            )
        if view.here and view.other_workspace_id is None:
            plan.select.append((account.id, True, choice.history_months))
            continue
        if view.other_selected and account.workspace_id in (None, workspace_id):
            # Selected elsewhere; an old copy or our own login's entry is here: take the
            # active one.
            source = next(
                r
                for r in rows_by_customer[choice.customer_id]
                if r.selected and r.workspace_id == view.other_workspace_id
            )
            stale = account.id
        elif view.other_workspace_id is not None:
            source, stale = account, None
        else:
            plan.assign.append((account.id, choice.history_months))
            continue
        if not choice.move:
            where = conn.workspace_names.get(view.other_workspace_id, "another workspace")
            raise InOtherWorkspace(
                f"{label} is in {where}. Confirm moving it here (its history moves too)."
            )
        if not await can_manage(session, source.workspace_id):
            raise Forbidden(f"Only someone who manages the workspace that has {label} can move it")
        login_id = account.integration_id if per_workspace(platform) else None
        plan.move.append((source.id, choice.history_months, stale, login_id))
        moved.append(label)

    async with system_session() as sys:
        for account_id, months in plan.assign:
            await sys.execute(
                update(AdAccount)
                .where(AdAccount.id == account_id, AdAccount.workspace_id.is_(None))
                .values(workspace_id=workspace_id, selected=True, history_months=months)
            )
        for account_id, selected, months in plan.select:
            await sys.execute(
                update(AdAccount)
                .where(AdAccount.id == account_id, AdAccount.workspace_id == workspace_id)
                .values(selected=selected, history_months=months)
            )
        for account_id, months, stale, login_id in plan.move:
            if stale is not None:
                # An older copy of the same data in this workspace, or an unused entry.
                await sys.execute(delete(AdAccount).where(AdAccount.id == stale))
            await _move(sys, account_id, workspace_id, login_id)
            await sys.execute(
                update(AdAccount)
                .where(AdAccount.id == account_id)
                .values(selected=True, history_months=months)
            )
    return moved


async def keep_here(
    session: AsyncSession,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    customer_id: int,
    platform: str = GOOGLE_ADS,
) -> list[uuid.UUID]:
    """An account selected in several workspaces: keep importing it only here.
    The other workspaces keep what they imported but stop importing it."""
    await require_manage(session, workspace_id)
    conn = await get_connection(session, user_id, workspace_id, platform)
    view = next((v for v in conn.accounts if v.account.customer_id == customer_id), None)
    if view is None or not view.here or not view.account.selected:
        raise InvalidSelection("This account is not imported in this workspace")
    for other in view.also_selected_in:
        if not await can_manage(session, other):
            raise Forbidden("You can't change the other workspace; ask an owner or admin")
    if view.also_selected_in:
        async with system_session() as sys:
            await sys.execute(
                update(AdAccount)
                .where(
                    AdAccount.organization_id == conn.organization_id,
                    AdAccount.platform == platform,
                    AdAccount.customer_id == customer_id,
                    AdAccount.workspace_id.in_(view.also_selected_in),
                )
                .values(selected=False)
            )
    return view.also_selected_in


class ImportRunning(Exception):
    pass


async def delete_account_data(
    session: AsyncSession,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    customer_id: int,
    platform: str = GOOGLE_ADS,
) -> tuple[str, int]:
    """Owners and admins: permanently delete everything imported for one account in
    this workspace (reports, settings, coverage, job history, outcome mapping) and
    stop importing it. The account stays listed, so it can be chosen and imported
    again. Returns the account's name and how many rows were deleted."""
    if not await can_read(session, workspace_id):
        raise NotFound("workspace")
    org = await organization_of(session, workspace_id)
    if not await is_org_admin(session, org):
        raise Forbidden("Only owners and admins can delete imported data")
    account = await session.scalar(
        select(AdAccount).where(
            AdAccount.workspace_id == workspace_id,
            AdAccount.platform == platform,
            AdAccount.customer_id == customer_id,
        )
    )
    if account is None:
        raise NotFound("ad account")
    tables = _owned_tables()
    jobs = next(t for t in tables if t.name == "sync_jobs")
    deleted = 0
    async with system_session() as sys:
        running = await sys.scalar(
            select(func.count())
            .select_from(jobs)
            .where(jobs.c.ad_account_id == account.id, jobs.c.status == "running")
        )
        if running:
            raise ImportRunning(
                "An import is running for this account. Try again in a few minutes."
            )
        await sys.execute(
            update(AdAccount).where(AdAccount.id == account.id).values(selected=False)
        )
        for tbl in reversed(tables):  # children before parents
            result = await sys.execute(
                delete(tbl).where(
                    tbl.c.ad_account_id == account.id, tbl.c.workspace_id == workspace_id
                )
            )
            deleted += result.rowcount or 0
    return account.name or str(customer_id), deleted


# --- Disconnecting -----------------------------------------------------------------


async def require_manage_login(session: AsyncSession, user_id: uuid.UUID, integration_id):
    integration = await session.get(Integration, integration_id)
    if integration is None:
        raise NotFound("ad platform connection")
    if not (await is_org_admin(session, integration.organization_id)) and (
        integration.connected_by != user_id
    ):
        raise Forbidden("Only owners, admins or whoever connected this login can change it")
    return integration


async def disconnect(
    session: AsyncSession, user_id: uuid.UUID, gateway, integration_id, revoke: bool = True
) -> list[uuid.UUID]:
    """Revoke at the platform (Google or Meta: ``gateway.revoke(token)``, skipped with
    ``revoke=False``) and delete our credential. Accounts stop importing in every
    workspace that uses this login; imported data stays. Returns those workspaces."""
    integration = await require_manage_login(session, user_id, integration_id)
    loaded = None
    try:
        loaded = await _load_refresh_token(integration.id) if revoke else None
    except crypto.CredentialKeyError:
        log.warning("cannot decrypt credential to revoke it; deleting it anyway")
    if loaded is not None:
        await gateway.revoke(loaded[1])
    async with system_session() as sys:
        await sys.execute(
            delete(IntegrationCredential).where(
                IntegrationCredential.integration_id == integration.id
            )
        )
        await sys.execute(
            update(Integration)
            .where(Integration.id == integration.id)
            .values(status=IntegrationStatus.DISCONNECTED, last_error=None)
        )
        affected = (
            await sys.scalars(
                update(AdAccount)
                .where(AdAccount.integration_id == integration.id, AdAccount.selected.is_(True))
                .values(selected=False)
                .returning(AdAccount.workspace_id)
            )
        ).all()
    return sorted(set(affected))
