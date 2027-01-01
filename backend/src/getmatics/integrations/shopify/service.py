"""Shopify connections: save a grant, describe stores, change settings, disconnect.

A store belongs to one organization (one integration row per store, provider
'shopify') and to one workspace. Its token is kept encrypted in
integration_credentials, like Google refresh tokens; tenant sessions never read it.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.db import system_session
from getmatics.integrations import crypto
from getmatics.integrations.models import Integration, IntegrationCredential, IntegrationStatus
from getmatics.integrations.service import (
    Forbidden,
    NotFound,
    organization_of,
    require_manage,
)
from getmatics.integrations.shopify import models as m
from getmatics.integrations.shopify.gateway import Token

REQUIRED_SCOPES = {"read_orders", "read_products"}


class InOtherWorkspace(Exception):
    def __init__(self, workspace_name: str):
        super().__init__(workspace_name)
        self.workspace_name = workspace_name


async def save_grant(
    session: AsyncSession,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    shop: str,
    client_id: str,
    token: Token,
) -> uuid.UUID:
    """Record the store connection for the workspace. ``session`` is the user's tenant
    session (permission check). Returns the store id."""
    await require_manage(session, workspace_id)
    org = await organization_of(session, workspace_id)
    now = datetime.now(UTC)
    async with system_session() as sys:
        store = await sys.scalar(
            select(m.ShopifyStore).where(
                m.ShopifyStore.organization_id == org, m.ShopifyStore.shop_domain == shop
            )
        )
        if store is not None and store.workspace_id != workspace_id:
            from getmatics.tenancy.models import Workspace

            name = await sys.scalar(
                select(Workspace.name).where(Workspace.id == store.workspace_id)
            )
            raise InOtherWorkspace(name or "another workspace")
        if store is None:
            integration = Integration(
                id=uuid.uuid4(),
                organization_id=org,
                provider=m.PROVIDER,
                status=IntegrationStatus.CONNECTED,
                connected_by=user_id,
            )
            sys.add(integration)
            await sys.flush()
            store = m.ShopifyStore(
                id=uuid.uuid4(),
                organization_id=org,
                workspace_id=workspace_id,
                integration_id=integration.id,
                shop_domain=shop,
                client_id=client_id,
            )
            sys.add(store)
        else:
            integration = await sys.get(Integration, store.integration_id)
        integration.status = IntegrationStatus.CONNECTED
        integration.external_user_email = shop  # shown as the connection's name
        integration.connected_by = user_id
        integration.connected_at = now
        integration.last_error = None
        store.client_id = client_id
        store.last_error = None
        store.bulk_operation_id = None
        store.bulk_kind = None
        await sys.flush()
        credential = await sys.get(IntegrationCredential, integration.id)
        if credential is None:
            credential = IntegrationCredential(integration_id=integration.id, organization_id=org)
            sys.add(credential)
        credential.refresh_token_encrypted = crypto.encrypt(token.to_json())
        credential.scopes = " ".join(sorted(token.scopes))
        return store.id


@dataclass
class StoreView:
    store: m.ShopifyStore
    status: IntegrationStatus
    connection_error: str | None
    connected_at: datetime | None
    orders: int
    excluded_orders: int
    test_orders: int  # not cancelled
    first_order: date | None
    last_order: date | None
    products: int
    variants_with_cost: int
    variants: int

    @property
    def sync_state(self) -> str:
        s = self.store
        if self.status != IntegrationStatus.CONNECTED:
            return self.status.value
        if not s.history_done:
            return "importing_history"
        if s.bulk_kind in ("orders", "products") or s.orders_synced_at is None:
            # Exporting now, or "Sync now" asked for a refresh the sync loop will start.
            return "refreshing"
        if s.last_error:
            return "needs_attention"
        return "up_to_date"


async def list_stores(session: AsyncSession, workspace_id: uuid.UUID) -> list[StoreView]:
    """Stores of the workspace, as the user may see them (tenant session)."""
    stores = (
        await session.scalars(
            select(m.ShopifyStore)
            .where(m.ShopifyStore.workspace_id == workspace_id)
            .order_by(m.ShopifyStore.created_at)
        )
    ).all()
    views = []
    for s in stores:
        integration = await session.get(Integration, s.integration_id)
        counts = (
            await session.execute(
                select(
                    func.count(),
                    func.min(m.orders.c.order_date),
                    func.max(m.orders.c.order_date),
                    func.count().filter(m.orders.c.cancelled_at.is_not(None)),
                    func.count().filter(m.orders.c.test & m.orders.c.cancelled_at.is_(None)),
                ).where(m.orders.c.store_id == s.id)
            )
        ).one()
        variants = (
            await session.execute(
                select(func.count(), func.count(m.variants.c.unit_cost)).where(
                    m.variants.c.store_id == s.id
                )
            )
        ).one()
        products = await session.scalar(
            select(func.count()).select_from(m.products).where(m.products.c.store_id == s.id)
        )
        views.append(
            StoreView(
                store=s,
                status=integration.status if integration else IntegrationStatus.DISCONNECTED,
                connection_error=integration.last_error if integration else None,
                connected_at=integration.connected_at if integration else None,
                orders=counts[0],
                first_order=counts[1],
                last_order=counts[2],
                excluded_orders=counts[3] + (0 if s.include_test_orders else counts[4]),
                test_orders=counts[4],
                products=products or 0,
                variants_with_cost=variants[1],
                variants=variants[0],
            )
        )
    return views


async def get_store(
    session: AsyncSession, workspace_id: uuid.UUID, store_id: uuid.UUID
) -> m.ShopifyStore:
    store = await session.scalar(
        select(m.ShopifyStore).where(
            m.ShopifyStore.id == store_id, m.ShopifyStore.workspace_id == workspace_id
        )
    )
    if store is None:
        raise NotFound("store")
    return store


async def update_store(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    store_id: uuid.UUID,
    history_months: int | None = None,
    include_test_orders: bool | None = None,
) -> None:
    await require_manage(session, workspace_id)
    store = await get_store(session, workspace_id, store_id)
    async with system_session() as sys:
        row = await sys.get(m.ShopifyStore, store.id)
        if include_test_orders is not None:
            row.include_test_orders = include_test_orders
        if history_months is None:
            return
        if history_months > row.history_months:
            # Longer history: export again from the new start (rows are upserted).
            row.history_done = False
            row.history_from = None
        row.history_months = history_months


async def request_sync(session: AsyncSession, workspace_id: uuid.UUID, store_id: uuid.UUID) -> None:
    await require_manage(session, workspace_id)
    store = await get_store(session, workspace_id, store_id)
    async with system_session() as sys:
        row = await sys.get(m.ShopifyStore, store.id)
        row.orders_synced_at = None
        row.products_synced_at = None
        row.last_error = None


async def disconnect(
    session: AsyncSession, workspace_id: uuid.UUID, store_id: uuid.UUID, delete_data: bool
) -> m.ShopifyStore:
    """Forget the store's token (the synced data stays unless ``delete_data``, which
    only organization owners and admins may do)."""
    await require_manage(session, workspace_id)
    store = await get_store(session, workspace_id, store_id)
    if delete_data:
        admin = await session.scalar(
            select(func.app_is_org_admin(store.organization_id))  # type: ignore[attr-defined]
        )
        if not admin:
            raise Forbidden("Only organization owners and admins can delete imported data")
    async with system_session() as sys:
        credential = await sys.get(IntegrationCredential, store.integration_id)
        if credential is not None:
            await sys.delete(credential)
        integration = await sys.get(Integration, store.integration_id)
        if delete_data:
            await sys.delete(integration)  # cascades to the store and its data
        elif integration is not None:
            integration.status = IntegrationStatus.DISCONNECTED
            integration.last_error = None
            row = await sys.get(m.ShopifyStore, store.id)
            row.bulk_operation_id = None
            row.bulk_kind = None
    return store


async def workspace_stores(session: AsyncSession, workspace_id: uuid.UUID) -> list[m.ShopifyStore]:
    """Stores whose data counts for the workspace (connected or not: history stays)."""
    return list(
        (
            await session.scalars(
                select(m.ShopifyStore).where(m.ShopifyStore.workspace_id == workspace_id)
            )
        ).all()
    )


async def handle_webhook(topic: str, shop: str, payload: dict) -> None:
    """Privacy compliance and uninstall webhooks. We hold no customer names, emails,
    phone numbers or addresses: only customer ids on orders."""
    from sqlalchemy import delete, update

    async with system_session() as sys:
        stores = (
            await sys.scalars(select(m.ShopifyStore).where(m.ShopifyStore.shop_domain == shop))
        ).all()
        for store in stores:
            if topic == "app/uninstalled":
                await sys.execute(
                    update(Integration)
                    .where(Integration.id == store.integration_id)
                    .values(
                        status=IntegrationStatus.NEEDS_RECONNECT,
                        last_error=(
                            "The getmatics app was removed from the store. Connect it again."
                        ),
                    )
                )
                await sys.execute(
                    delete(IntegrationCredential).where(
                        IntegrationCredential.integration_id == store.integration_id
                    )
                )
            elif topic == "customers/redact":
                cid = (payload.get("customer") or {}).get("id")
                if cid is not None:
                    await sys.execute(
                        update(m.orders)
                        .where(m.orders.c.store_id == store.id, m.orders.c.customer_id == int(cid))
                        .values(customer_id=None)
                    )
            elif topic == "shop/redact":
                # 48 hours after uninstall: erase the store and everything synced from it.
                await sys.execute(delete(Integration).where(Integration.id == store.integration_id))
            # customers/data_request: nothing personal is stored beyond the order
            # history the merchant already has; acknowledged.
