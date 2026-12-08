"""Database engine and sessions.

Every tenant-owned table has Postgres Row Level Security turned on and forced, so
a query only sees rows the signed-in user may see, even if a WHERE clause is
forgotten. The identity is passed to Postgres per transaction:

- ``tenant_session(user_id)`` sets ``app.user_id``; policies filter on it.
- ``system_session()`` sets ``app.bypass_rls`` for trusted background work
  (seeding, sync jobs). Never use it for a request made by a user.

Both settings are transaction-local (``set_config(..., true)``), which is safe
with Neon's pooled (PgBouncer, transaction mode) connection string.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from getmatics.config import get_settings


@lru_cache
def get_engine() -> AsyncEngine:
    settings = get_settings()
    return create_async_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
        # PgBouncer in transaction mode cannot keep server-side prepared statements.
        connect_args={"prepare_threshold": None},
    )


@lru_cache
def _sessionmaker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(), expire_on_commit=False)


@asynccontextmanager
async def tenant_session(user_id: uuid.UUID) -> AsyncIterator[AsyncSession]:
    """A transaction that can only see what ``user_id`` may see. Commits on success."""
    async with _sessionmaker()() as session, session.begin():
        await session.execute(
            text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(user_id)}
        )
        yield session


@asynccontextmanager
async def system_session() -> AsyncIterator[AsyncSession]:
    """A transaction that bypasses tenant policies. For trusted background work only."""
    async with _sessionmaker()() as session, session.begin():
        await session.execute(text("SELECT set_config('app.bypass_rls', 'on', true)"))
        yield session


@asynccontextmanager
async def identity_session() -> AsyncIterator[AsyncSession]:
    """A transaction with no tenant identity: only the users table is reachable."""
    async with _sessionmaker()() as session, session.begin():
        yield session
