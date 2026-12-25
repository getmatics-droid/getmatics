"""Notice quickly when someone removes getmatics' access at Google or Meta.

Neither platform tells us, so without this a removed login looks connected until the
next import (up to 6 hours later). Every stored login is checked from the sync loop,
and a workspace's own logins when it is opened. A check asks the platform for one
small thing (Google: a new access token; Meta: the granted permissions) and uses no
Google Ads API operations. Only a clear refusal changes a login's status; network
trouble and outages leave it alone.

Shopify needs no check here: it sends an uninstall webhook, and every store is read
every 30 minutes.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import exists, func, or_, select, update

from getmatics.auth.routes import current_user_id
from getmatics.db import system_session, tenant_session
from getmatics.integrations import crypto, service
from getmatics.integrations.google_ads.gateway import (
    GoogleAdsGateway,
    GoogleError,
    ReconnectNeeded,
)
from getmatics.integrations.google_web.gateway import GoogleWebGateway
from getmatics.integrations.google_web.models import GA_PROVIDER, GSC_PROVIDER
from getmatics.integrations.meta_ads.gateway import (
    MetaAdsGateway,
    MetaError,
    MetaReconnectNeeded,
)
from getmatics.integrations.models import (
    GOOGLE_ADS_PROVIDER,
    META_ADS_PROVIDER,
    AdAccount,
    Integration,
    IntegrationCredential,
    IntegrationStatus,
)
from getmatics.sync import tables as t

log = logging.getLogger(__name__)

CHECKED = (GOOGLE_ADS_PROVIDER, GA_PROVIDER, GSC_PROVIDER, META_ADS_PROVIDER)
USABLE = (IntegrationStatus.CONNECTED, IntegrationStatus.ERROR)
LOOP_EVERY_SECONDS = 600
# Opening pages quickly one after another asks the platforms once.
MIN_INTERVAL_SECONDS = 15
CONCURRENCY = 5


@dataclass(frozen=True)
class Gateways:
    google_ads: GoogleAdsGateway
    google_web: GoogleWebGateway
    meta: MetaAdsGateway


async def _refusal(gateways: Gateways, provider: str, credential: IntegrationCredential):
    """Why the platform no longer accepts this login, or None if it does (or we
    cannot tell right now)."""
    try:
        token = crypto.decrypt(credential.refresh_token_encrypted)
        if provider == META_ADS_PROVIDER:
            if credential.expires_at is not None and credential.expires_at <= datetime.now(UTC):
                return "The Meta connection expired. Please reconnect Meta Ads."
            await gateways.meta.get_all(token, "me/permissions", {})
        elif provider == GOOGLE_ADS_PROVIDER:
            await gateways.google_ads.access_token(token)
        else:
            await gateways.google_web.access_token(token)
    except (ReconnectNeeded, MetaReconnectNeeded) as exc:
        return str(exc)
    except (GoogleError, MetaError, crypto.CredentialKeyError) as exc:
        log.info("login check inconclusive", extra={"provider": provider, "error": str(exc)})
    return None


async def _mark(integration_id: uuid.UUID, checked: bytes, message: str) -> bool:
    """Mark the login as needing a reconnect, unless it was reconnected (its credential
    replaced) or disconnected while we were asking."""
    async with system_session() as s:
        marked = await s.scalar(
            update(Integration)
            .where(
                Integration.id == integration_id,
                Integration.status.in_(USABLE),
                exists().where(
                    IntegrationCredential.integration_id == integration_id,
                    IntegrationCredential.refresh_token_encrypted == checked,
                ),
            )
            .values(status=IntegrationStatus.NEEDS_RECONNECT, last_error=message)
            .returning(Integration.id)
        )
        if marked is None:
            return False
        accounts = select(AdAccount.id).where(AdAccount.integration_id == integration_id)
        await s.execute(
            update(t.sync_jobs)
            .where(t.sync_jobs.c.ad_account_id.in_(accounts), t.sync_jobs.c.status == "queued")
            .values(status="cancelled", last_error=message, finished_at=func.now())
        )
    return True


async def check_logins(
    gateways: Gateways,
    *where,
    recent: dict[uuid.UUID, float] | None = None,
) -> list[uuid.UUID]:
    """Check the stored logins matching ``where``. Returns the ones that turned out to
    be refused. ``recent``: when each was last checked, to skip very fresh ones."""
    async with system_session() as s:
        rows = (
            await s.execute(
                select(Integration, IntegrationCredential)
                .join(IntegrationCredential, IntegrationCredential.integration_id == Integration.id)
                .where(Integration.provider.in_(CHECKED), Integration.status.in_(USABLE), *where)
            )
        ).all()
    if recent is not None:
        now = time.monotonic()
        for old in [k for k, at in recent.items() if now - at >= MIN_INTERVAL_SECONDS]:
            del recent[old]
        rows = [r for r in rows if r[0].id not in recent]
        recent.update({r[0].id: now for r in rows})
    limit = asyncio.Semaphore(CONCURRENCY)

    async def one(integration: Integration, credential: IntegrationCredential):
        async with limit:
            message = await _refusal(gateways, integration.provider, credential)
        if message and await _mark(integration.id, credential.refresh_token_encrypted, message):
            log.info(
                "login no longer accepted",
                extra={"integration_id": str(integration.id), "provider": integration.provider},
            )
            return integration.id
        return None

    found = await asyncio.gather(*(one(i, c) for i, c in rows))
    return [i for i in found if i is not None]


# --- API ------------------------------------------------------------------------

router = APIRouter(prefix="/api/workspaces/{workspace_id}/connections", tags=["connections"])


class CheckOut(BaseModel):
    # True when a login turned out to be refused: the page reloads its connections.
    changed: bool


@router.post("/check", response_model=CheckOut)
async def check_workspace(
    workspace_id: uuid.UUID,
    request: Request,
    user_id: Annotated[uuid.UUID, Depends(current_user_id)],
) -> CheckOut:
    """Ask Google and Meta whether this workspace's logins still work."""
    async with tenant_session(user_id) as session:
        if not await service.can_read(session, workspace_id):
            raise HTTPException(404, "Workspace not found")
        org = await service.organization_of(session, workspace_id)
    state = request.app.state
    refused = await check_logins(
        Gateways(state.google_ads, state.google_web, state.meta_ads),
        Integration.organization_id == org,
        # Google logins are shared by the organization; Meta logins are per workspace.
        or_(Integration.workspace_id.is_(None), Integration.workspace_id == workspace_id),
        recent=state.login_checks,
    )
    return CheckOut(changed=bool(refused))
