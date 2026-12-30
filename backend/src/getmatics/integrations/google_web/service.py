"""Google Analytics and Search Console connections.

A Google login is connected once per organization and product (``Integration`` with
provider google_analytics or search_console), like Google Ads logins. Any workspace
of the organization can then add GA4 properties or Search Console sites that login
can read (``WebSource`` rows). Removing a source deletes its imported data (it can be
imported again at any time); disconnecting a login revokes it at Google and stops
every source that uses it, keeping their data.

Permission checks run in tenant sessions; writes run in system sessions after them.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.db import system_session
from getmatics.integrations import crypto
from getmatics.integrations.google_ads.gateway import GoogleError, ReconnectNeeded, TokenGrant
from getmatics.integrations.google_web import models as m
from getmatics.integrations.google_web.gateway import GoogleWebGateway
from getmatics.integrations.models import Integration, IntegrationCredential, IntegrationStatus
from getmatics.integrations.service import (
    Forbidden,
    NotFound,
    organization_of,
    require_manage,
    require_manage_login,
)

log = logging.getLogger(__name__)


class BadRequest(ValueError):
    pass


async def save_grant(
    session: AsyncSession,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    provider: str,
    grant: TokenGrant,
) -> uuid.UUID:
    """Store (or replace) the organization's login for this product, matched by email."""
    await require_manage(session, workspace_id)
    org = await organization_of(session, workspace_id)
    async with system_session() as sys:
        integration = None
        if grant.email:
            integration = await sys.scalar(
                select(Integration).where(
                    Integration.organization_id == org,
                    Integration.provider == provider,
                    func.lower(Integration.external_user_email) == grant.email.lower(),
                )
            )
        if integration is None:
            integration = Integration(id=uuid.uuid4(), organization_id=org, provider=provider)
            sys.add(integration)
        integration.status = IntegrationStatus.CONNECTED
        integration.external_user_email = grant.email
        integration.connected_by = user_id
        integration.connected_at = datetime.now(UTC)
        integration.last_error = None
        await sys.flush()
        credential = await sys.get(IntegrationCredential, integration.id)
        if credential is None:
            credential = IntegrationCredential(integration_id=integration.id, organization_id=org)
            sys.add(credential)
        credential.refresh_token_encrypted = crypto.encrypt(grant.refresh_token)
        credential.scopes = " ".join(sorted(grant.scopes))
        # Sources that stopped because the login needed reconnecting start again.
        await sys.execute(
            update(m.WebSource)
            .where(m.WebSource.integration_id == integration.id)
            .values(synced_at=None, last_error=None)
        )
        return integration.id


async def logins(session: AsyncSession, workspace_id: uuid.UUID) -> list[Integration]:
    org = await organization_of(session, workspace_id)
    return list(
        (
            await session.scalars(
                select(Integration)
                .where(
                    Integration.organization_id == org,
                    Integration.provider.in_([m.GA_PROVIDER, m.GSC_PROVIDER]),
                )
                .order_by(Integration.created_at)
            )
        ).all()
    )


@dataclass
class SourceView:
    source: m.WebSource
    status: IntegrationStatus
    login_email: str | None
    days: int
    first_day: date | None
    last_day: date | None

    @property
    def sync_state(self) -> str:
        s = self.source
        if self.status != IntegrationStatus.CONNECTED:
            return self.status.value
        if s.synced_at is None:
            return "refreshing" if s.history_from else "importing_history"
        if not s.history_done:
            return "importing_history"
        if s.last_error:
            return "needs_attention"
        return "up_to_date"


async def list_sources(session: AsyncSession, workspace_id: uuid.UUID) -> list[SourceView]:
    sources = (
        await session.scalars(
            select(m.WebSource)
            .where(m.WebSource.workspace_id == workspace_id)
            .order_by(m.WebSource.kind, m.WebSource.created_at)
        )
    ).all()
    out = []
    for s in sources:
        integration = await session.get(Integration, s.integration_id)
        table = m.ga_daily if s.kind == "ga4" else m.gsc_daily
        days, first, last = (
            await session.execute(
                select(func.count(), func.min(table.c.day), func.max(table.c.day)).where(
                    table.c.source_id == s.id
                )
            )
        ).one()
        out.append(
            SourceView(
                source=s,
                status=integration.status if integration else IntegrationStatus.DISCONNECTED,
                login_email=integration.external_user_email if integration else None,
                days=days,
                first_day=first,
                last_day=last,
            )
        )
    return out


async def _token(gateway: GoogleWebGateway, integration_id: uuid.UUID) -> str:
    async with system_session() as sys:
        credential = await sys.get(IntegrationCredential, integration_id)
    if credential is None:
        raise ReconnectNeeded("This Google login is not connected any more. Connect it again.")
    return await gateway.access_token(crypto.decrypt(credential.refresh_token_encrypted))


async def mark_reconnect(integration_id: uuid.UUID, message: str) -> None:
    async with system_session() as sys:
        await sys.execute(
            update(Integration)
            .where(Integration.id == integration_id)
            .values(status=IntegrationStatus.NEEDS_RECONNECT, last_error=message)
        )


async def available(
    session: AsyncSession, gateway: GoogleWebGateway, workspace_id: uuid.UUID, product: str
) -> list[dict[str, Any]]:
    """What the organization's logins for ``product`` can read, live from Google, and
    whether each is already in this workspace."""
    await require_manage(session, workspace_id)
    provider, kind = m.PRODUCTS[product]
    here = {
        s.external_id
        for s in await session.scalars(
            select(m.WebSource).where(
                m.WebSource.workspace_id == workspace_id, m.WebSource.kind == kind
            )
        )
    }
    out: list[dict[str, Any]] = []
    for login in await logins(session, workspace_id):
        if login.provider != provider or login.status != IntegrationStatus.CONNECTED:
            continue
        entry: dict[str, Any] = {
            "login_id": login.id,
            "email": login.external_user_email,
            "items": [],
            "error": None,
        }
        try:
            token = await _token(gateway, login.id)
            items = (
                await gateway.ga_properties(token)
                if kind == "ga4"
                else await gateway.gsc_sites(token)
            )
            entry["items"] = [{**i, "added": i["id"] in here} for i in items]
        except ReconnectNeeded as exc:
            await mark_reconnect(login.id, str(exc))
            entry["error"] = str(exc)
        except GoogleError as exc:
            entry["error"] = str(exc)
        out.append(entry)
    return out


async def add_source(
    session: AsyncSession,
    gateway: GoogleWebGateway,
    workspace_id: uuid.UUID,
    product: str,
    login_id: uuid.UUID,
    external_id: str,
    history_months: int,
) -> uuid.UUID:
    await require_manage(session, workspace_id)
    provider, kind = m.PRODUCTS[product]
    org = await organization_of(session, workspace_id)
    login = await session.get(Integration, login_id)
    if login is None or login.organization_id != org or login.provider != provider:
        raise NotFound("google login")
    if login.status != IntegrationStatus.CONNECTED:
        raise BadRequest("This Google login needs reconnecting first.")
    history_months = max(1, min(history_months, m.MAX_HISTORY[kind]))
    token = await _token(gateway, login.id)
    # Check access (and read names) before adding: never trust the id from the browser.
    if kind == "ga4":
        if not external_id.isdigit():
            raise BadRequest("Not a Google Analytics 4 property id.")
        known = {p["id"]: p for p in await gateway.ga_properties(token)}
        if external_id not in known:
            raise BadRequest("This Google login cannot read that property.")
        info = await gateway.ga_property(token, external_id)
        name = info["name"] or known[external_id]["name"]
        account = known[external_id]["account_name"]
        currency, tz = info["currency_code"], info["time_zone"]
    else:
        if external_id not in {s["id"] for s in await gateway.gsc_sites(token)}:
            raise BadRequest("This Google login cannot read that Search Console site.")
        name = external_id.removeprefix("sc-domain:")
        account, currency, tz = None, None, "America/Los_Angeles"  # Search Console's dates
    async with system_session() as sys:
        existing = await sys.scalar(
            select(m.WebSource).where(
                m.WebSource.workspace_id == workspace_id,
                m.WebSource.kind == kind,
                m.WebSource.external_id == external_id,
            )
        )
        if existing is not None:
            existing.integration_id = login.id
            existing.synced_at = None
            existing.last_error = None
            return existing.id
        source = m.WebSource(
            id=uuid.uuid4(),
            organization_id=org,
            workspace_id=workspace_id,
            integration_id=login.id,
            kind=kind,
            external_id=external_id,
            name=name,
            account_name=account,
            currency_code=currency,
            time_zone=tz,
            history_months=history_months,
            history_done=False,
        )
        sys.add(source)
        return source.id


async def _get(session: AsyncSession, workspace_id: uuid.UUID, source_id: uuid.UUID):
    source = await session.scalar(
        select(m.WebSource).where(
            m.WebSource.id == source_id, m.WebSource.workspace_id == workspace_id
        )
    )
    if source is None:
        raise NotFound("source")
    return source


async def update_source(
    session: AsyncSession, workspace_id: uuid.UUID, source_id: uuid.UUID, history_months: int
) -> None:
    await require_manage(session, workspace_id)
    source = await _get(session, workspace_id, source_id)
    async with system_session() as sys:
        row = await sys.get(m.WebSource, source.id)
        months = max(1, min(history_months, m.MAX_HISTORY[row.kind]))
        if months > row.history_months:
            row.history_done = False  # import further back from history_from
        row.history_months = months


async def request_sync(session: AsyncSession, workspace_id: uuid.UUID, source_id: uuid.UUID):
    await require_manage(session, workspace_id)
    source = await _get(session, workspace_id, source_id)
    async with system_session() as sys:
        await sys.execute(
            update(m.WebSource)
            .where(m.WebSource.id == source.id)
            .values(synced_at=None, last_error=None)
        )


async def remove_source(
    session: AsyncSession, workspace_id: uuid.UUID, source_id: uuid.UUID
) -> m.WebSource:
    """Remove the source from the workspace, with its imported data."""
    await require_manage(session, workspace_id)
    source = await _get(session, workspace_id, source_id)
    async with system_session() as sys:
        await sys.execute(delete(m.WebSource).where(m.WebSource.id == source.id))
    return source


async def disconnect_login(
    session: AsyncSession, user_id: uuid.UUID, gateway: GoogleWebGateway, integration_id
) -> Integration:
    integration = await require_manage_login(session, user_id, integration_id)
    if integration.provider not in (m.GA_PROVIDER, m.GSC_PROVIDER):
        raise NotFound("google login")
    try:
        async with system_session() as sys:
            credential = await sys.get(IntegrationCredential, integration.id)
        if credential is not None:
            await gateway.revoke(crypto.decrypt(credential.refresh_token_encrypted))
    except crypto.CredentialKeyError:
        log.warning("cannot decrypt credential to revoke it; deleting it anyway")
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
    return integration


__all__ = ["BadRequest", "Forbidden", "NotFound"]
