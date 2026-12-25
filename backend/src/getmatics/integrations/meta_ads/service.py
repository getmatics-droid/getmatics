"""Meta Ads connections: store the token, list the ad accounts it reaches, and choose
which Meta events count as conversions.

A Meta login (a person, or a business portfolio's system user) belongs to the workspace
it was connected in; other workspaces connect their own, also when it is the same
Facebook user. Its ad accounts are listed as ``AdAccount`` rows with platform
``meta_ads`` and chosen with the same functions as Google Ads accounts
(``integrations.service``).
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select, true, update
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.db import system_session
from getmatics.integrations import crypto
from getmatics.integrations.meta_ads import reports
from getmatics.integrations.meta_ads.gateway import (
    MetaAdsGateway,
    MetaApiError,
    MetaError,
    MetaGrant,
    MetaReconnectNeeded,
)
from getmatics.integrations.models import (
    META_ADS_PROVIDER,
    AdAccount,
    Integration,
    IntegrationCredential,
    IntegrationStatus,
)
from getmatics.integrations.service import (
    InvalidSelection,
    NotFound,
    RefreshOutcome,
    organization_of,
    require_manage,
)
from getmatics.sync import tables as t

log = logging.getLogger(__name__)


async def save_grant(
    session: AsyncSession, user_id: uuid.UUID, workspace_id: uuid.UUID, grant: MetaGrant
) -> uuid.UUID:
    """Record a Meta login for this workspace (or refresh it, matched by its Meta id)
    and store its token. ``session`` is the user's tenant session."""
    await require_manage(session, workspace_id)
    org = await organization_of(session, workspace_id)
    now = datetime.now(UTC)
    ciphertext = crypto.encrypt(grant.access_token)
    async with system_session() as sys:
        integration = None
        for candidate in (
            await sys.scalars(
                select(Integration).where(
                    Integration.workspace_id == workspace_id,
                    Integration.provider == META_ADS_PROVIDER,
                )
            )
        ).all():
            if (candidate.external_user_email or "").endswith(f"({grant.user_id})"):
                integration = candidate
        if integration is None:
            integration = Integration(
                id=uuid.uuid4(),
                organization_id=org,
                workspace_id=workspace_id,
                provider=META_ADS_PROVIDER,
            )
            sys.add(integration)
        integration.status = IntegrationStatus.CONNECTED
        integration.external_user_email = grant.label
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
        credential.expires_at = grant.expires_at
        return integration.id


async def used_elsewhere(meta_user_id: str, except_id: uuid.UUID | None = None) -> bool:
    """Whether another connection still holds a token of this Meta user. Meta can only
    remove the app's permission for the whole user, which would break those too."""
    async with system_session() as sys:
        found = await sys.scalar(
            select(Integration.id)
            .join(IntegrationCredential, IntegrationCredential.integration_id == Integration.id)
            .where(
                Integration.provider == META_ADS_PROVIDER,
                Integration.external_user_email.endswith(f"({meta_user_id})", autoescape=True),
                Integration.id != except_id if except_id else true(),
            )
            .limit(1)
        )
    return found is not None


async def discard(gateway: MetaAdsGateway, grant: MetaGrant) -> None:
    """A login we will not keep: give the permission back, unless a saved connection
    of the same Meta user depends on it."""
    if not await used_elsewhere(grant.user_id):
        await gateway.revoke(grant.access_token)


async def load_token(integration_id: uuid.UUID) -> tuple[Integration, str, frozenset[str]] | None:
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
    scopes = frozenset((credential.scopes or "").split())
    return integration, crypto.decrypt(credential.refresh_token_encrypted), scopes


async def refresh_accounts(gateway: MetaAdsGateway, integration_id: uuid.UUID) -> RefreshOutcome:
    """Re-read a Meta login's ad accounts and update the catalog. Call only after a
    permission check (it runs as system)."""
    loaded = await load_token(integration_id)
    if loaded is None:
        raise NotFound("meta ads connection")
    integration, token, scopes = loaded

    status, message = IntegrationStatus.CONNECTED, None
    found = None
    try:
        found = await gateway.ad_accounts(token, scopes)
    except MetaReconnectNeeded as exc:
        status, message = IntegrationStatus.NEEDS_RECONNECT, str(exc)
    except MetaApiError as exc:
        status, message = IntegrationStatus.ERROR, str(exc)
    except MetaError as exc:  # network, Meta outage: keep the status
        status, message = integration.status, str(exc)

    now = datetime.now(UTC)
    count = 0
    async with system_session() as sys:
        row = await sys.get(Integration, integration.id)
        assert row is not None
        row.status = status
        row.last_error = message
        if found is not None:
            row.accounts_refreshed_at = now
            existing: dict[int, list[AdAccount]] = {}
            for a in (
                await sys.scalars(select(AdAccount).where(AdAccount.integration_id == row.id))
            ).all():
                existing.setdefault(a.customer_id, []).append(a)
            seen = set()
            for meta in found:
                seen.add(meta.account_id)
                accounts = existing.get(meta.account_id)
                if not accounts:
                    accounts = [
                        AdAccount(
                            id=uuid.uuid4(),
                            organization_id=row.organization_id,
                            workspace_id=None,
                            integration_id=row.id,
                            platform=META_ADS_PROVIDER,
                            customer_id=meta.account_id,
                            selected=False,
                        )
                    ]
                    sys.add(accounts[0])
                for account in accounts:
                    account.platform = META_ADS_PROVIDER
                    account.login_customer_id = meta.account_id
                    account.manager_customer_id = meta.business_id
                    account.manager_name = meta.business_name
                    account.name = meta.name
                    account.currency_code = meta.currency
                    account.time_zone = meta.time_zone
                    account.is_manager = False
                    account.is_test_account = False
                    account.google_status = meta.status
                    # 1: reached through a business portfolio (shown under it).
                    account.level = 0 if "user" in meta.found_via else 1
                    account.accessible = True
            for customer_id, accounts in existing.items():
                if customer_id not in seen:
                    for account in accounts:
                        account.accessible = False
                        account.selected = False
            count = len(found)
            if not found and status == IntegrationStatus.CONNECTED:
                row.last_error = (
                    "This Meta login has no ad accounts we can read. Check that it was given "
                    "access to the ad accounts when connecting."
                )
    log.info(
        "meta ads accounts refreshed",
        extra={"integration_id": str(integration_id), "status": status.value, "accounts": count},
    )
    return RefreshOutcome(status=status, message=message, account_count=count)


async def set_conversion_events(
    session: AsyncSession, workspace_id: uuid.UUID, customer_id: int, events: list[str]
) -> AdAccount:
    """Choose which Meta events count as conversions for one ad account, then re-import
    its figures (conversions are worked out while importing)."""
    await require_manage(session, workspace_id)
    unknown = [e for e in events if e not in reports.EVENTS]
    if unknown or not events:
        raise InvalidSelection("Pick at least one known Meta event")
    account = await session.scalar(
        select(AdAccount).where(
            AdAccount.workspace_id == workspace_id,
            AdAccount.platform == META_ADS_PROVIDER,
            AdAccount.customer_id == customer_id,
        )
    )
    if account is None:
        raise NotFound("ad account")
    chosen = [k for k in reports.EVENTS if k in events]  # catalogue order
    async with system_session() as sys:
        await sys.execute(
            update(AdAccount).where(AdAccount.id == account.id).values(conversion_events=chosen)
        )
        # Figures were stored with the old choice: import them again, newest first.
        await sys.execute(
            t.data_coverage.delete().where(t.data_coverage.c.ad_account_id == account.id)
        )
        await sys.execute(
            update(t.sync_jobs)
            .where(
                t.sync_jobs.c.ad_account_id == account.id,
                t.sync_jobs.c.status == "queued",
            )
            .values(
                status="cancelled", last_error="Conversion events changed", finished_at=func.now()
            )
        )
    account.conversion_events = chosen
    return account
