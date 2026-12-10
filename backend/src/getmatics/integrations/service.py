"""Google Ads connection: store the credential, discover accounts, keep the
account list and the user's selection up to date.

Permission checks run in tenant sessions (Row Level Security applies). Reading or
writing the encrypted credential happens in system sessions, always filtered by
the workspace id that the tenant check approved.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select, text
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
    MAX_HISTORY_MONTHS,
    AdAccount,
    Integration,
    IntegrationCredential,
    IntegrationStatus,
)

log = logging.getLogger(__name__)

GOOGLE_ADS = "google_ads"


class NotFound(Exception):
    pass


class Forbidden(Exception):
    pass


class InvalidSelection(ValueError):
    pass


async def can_read(session: AsyncSession, workspace_id: uuid.UUID) -> bool:
    return bool(
        await session.scalar(text("SELECT app_can_read_workspace(:ws)"), {"ws": workspace_id})
    )


async def can_manage(session: AsyncSession, workspace_id: uuid.UUID) -> bool:
    return bool(
        await session.scalar(text("SELECT app_can_manage_workspace(:ws)"), {"ws": workspace_id})
    )


async def require_manage(session: AsyncSession, workspace_id: uuid.UUID) -> None:
    if not await can_read(session, workspace_id):
        raise NotFound("workspace")
    if not await can_manage(session, workspace_id):
        raise Forbidden("Only owners, admins and managers can manage the Google Ads connection")


async def get_connection(
    session: AsyncSession, workspace_id: uuid.UUID
) -> tuple[Integration | None, list[AdAccount]]:
    if not await can_read(session, workspace_id):
        raise NotFound("workspace")
    integration = await session.scalar(
        select(Integration).where(
            Integration.workspace_id == workspace_id, Integration.provider == GOOGLE_ADS
        )
    )
    if integration is None:
        return None, []
    accounts = (
        await session.scalars(
            select(AdAccount)
            .where(AdAccount.integration_id == integration.id)
            .order_by(AdAccount.accessible.desc(), AdAccount.level, AdAccount.name)
        )
    ).all()
    return integration, list(accounts)


async def save_grant(
    session: AsyncSession, user_id: uuid.UUID, workspace_id: uuid.UUID, grant: TokenGrant
) -> uuid.UUID:
    """Mark the workspace's Google Ads connection as connected by this user.
    ``session`` is the user's tenant session; then call ``store_credential``."""
    await require_manage(session, workspace_id)
    now = datetime.now(UTC)
    integration = await session.scalar(
        select(Integration).where(
            Integration.workspace_id == workspace_id, Integration.provider == GOOGLE_ADS
        )
    )
    if integration is None:
        integration = Integration(id=uuid.uuid4(), workspace_id=workspace_id, provider=GOOGLE_ADS)
        session.add(integration)
    integration.status = IntegrationStatus.CONNECTED
    integration.external_user_email = grant.email
    integration.connected_by = user_id
    integration.connected_at = now
    integration.last_error = None
    await session.flush()
    return integration.id


async def store_credential(
    integration_id: uuid.UUID, workspace_id: uuid.UUID, grant: TokenGrant
) -> None:
    """Encrypt and store the refresh token. Call after ``save_grant`` has committed."""
    ciphertext = crypto.encrypt(grant.refresh_token)
    async with system_session() as sys:
        integration = await sys.get(Integration, integration_id)
        if integration is None or integration.workspace_id != workspace_id:
            raise NotFound("google ads connection")
        credential = await sys.get(IntegrationCredential, integration_id)
        if credential is None:
            credential = IntegrationCredential(
                integration_id=integration_id, workspace_id=workspace_id
            )
            sys.add(credential)
        credential.refresh_token_encrypted = ciphertext
        credential.scopes = " ".join(sorted(grant.scopes))


async def _load_refresh_token(workspace_id: uuid.UUID) -> tuple[Integration, str] | None:
    async with system_session() as sys:
        row = (
            await sys.execute(
                select(Integration, IntegrationCredential)
                .join(IntegrationCredential, IntegrationCredential.integration_id == Integration.id)
                .where(
                    Integration.workspace_id == workspace_id,
                    Integration.provider == GOOGLE_ADS,
                )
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


async def refresh_accounts(gateway: GoogleAdsGateway, workspace_id: uuid.UUID) -> RefreshOutcome:
    """Re-read the account list from Google and record the connection's state.

    Call only after a permission check for ``workspace_id`` (it runs as system)."""
    loaded = await _load_refresh_token(workspace_id)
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
        assert row is not None and row.workspace_id == workspace_id
        row.status = status
        row.last_error = message
        if result is not None:
            row.accounts_refreshed_at = now
            existing = {
                a.customer_id: a
                for a in (
                    await sys.scalars(
                        select(AdAccount).where(
                            AdAccount.integration_id == row.id,
                            AdAccount.workspace_id == workspace_id,
                        )
                    )
                ).all()
            }
            seen = set()
            for found in result.accounts:
                seen.add(found.customer_id)
                account = existing.get(found.customer_id)
                if account is None:
                    account = AdAccount(
                        id=uuid.uuid4(),
                        workspace_id=workspace_id,
                        integration_id=row.id,
                        customer_id=found.customer_id,
                        selected=False,
                    )
                    sys.add(account)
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
            for customer_id, account in existing.items():
                if customer_id not in seen:
                    account.accessible = False
                    account.selected = False
            count = len(result.accounts)
            if result.skipped and not result.accounts:
                row.last_error = "; ".join(sorted(set(result.skipped.values())))
    log.info(
        "google ads accounts refreshed",
        extra={"workspace_id": str(workspace_id), "status": status.value, "accounts": count},
    )
    return RefreshOutcome(status=status, message=message, account_count=count)


@dataclass(frozen=True)
class AccountChoice:
    customer_id: int
    selected: bool
    history_months: int


async def update_selection(
    session: AsyncSession, workspace_id: uuid.UUID, choices: list[AccountChoice]
) -> None:
    await require_manage(session, workspace_id)
    integration, accounts = await get_connection(session, workspace_id)
    if integration is None or integration.status == IntegrationStatus.DISCONNECTED:
        raise NotFound("google ads connection")
    by_id = {a.customer_id: a for a in accounts}
    for choice in choices:
        account = by_id.get(choice.customer_id)
        if account is None:
            raise InvalidSelection(f"Unknown account {choice.customer_id}")
        if not 1 <= choice.history_months <= MAX_HISTORY_MONTHS:
            raise InvalidSelection(f"History must be 1 to {MAX_HISTORY_MONTHS} months")
        if choice.selected and account.is_manager:
            raise InvalidSelection("Manager accounts have no ads of their own; pick its clients")
        if choice.selected and not account.accessible:
            raise InvalidSelection(f"Account {choice.customer_id} is no longer accessible")
        account.selected = choice.selected
        account.history_months = choice.history_months
    await session.flush()


async def disconnect(
    session: AsyncSession, gateway: GoogleAdsGateway, workspace_id: uuid.UUID
) -> None:
    """Revoke at Google, delete our credential, keep the account rows (and, from
    milestone 3, their data) so a reconnect picks up where it left off."""
    await require_manage(session, workspace_id)
    loaded = None
    try:
        loaded = await _load_refresh_token(workspace_id)
    except crypto.CredentialKeyError:
        log.warning("cannot decrypt credential to revoke it; deleting it anyway")
    if loaded is not None:
        await gateway.revoke(loaded[1])
    integration, _ = await get_connection(session, workspace_id)
    if integration is None:
        raise NotFound("google ads connection")
    async with system_session() as sys:
        credential = await sys.get(IntegrationCredential, integration.id)
        if credential is not None and credential.workspace_id == workspace_id:
            await sys.delete(credential)
    integration.status = IntegrationStatus.DISCONNECTED
    integration.last_error = None
    for account in (
        await session.scalars(select(AdAccount).where(AdAccount.integration_id == integration.id))
    ).all():
        account.selected = False
    await session.flush()
