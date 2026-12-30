"""Credits for in-app questions, and the referrals that earn them.

An account (see billing/plans.py) on the Free plan gets FREE_CREDITS_PER_WEEK credits every
week, Monday to Sunday in UTC; unused ones do not carry over. Someone who invites a new
user earns REFERRAL_CREDITS once, when that user first pays for a plan. Earned credits
never expire. They are used after the weekly ones, or on Pro after the day's questions.

One question costs one credit; one we could not answer costs nothing. Everything is in
the database, so a restart gives nothing back, and counted per account, so another
workspace gives no more either.
"""

from __future__ import annotations

import logging
import re
import secrets
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import (
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Table,
    Text,
    Uuid,
    func,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from getmatics.config import get_settings
from getmatics.db import system_session
from getmatics.tenancy.models import Base, Organization, Workspace

log = logging.getLogger(__name__)
CODE_RE = re.compile(r"^[A-Za-z0-9_-]{6,32}$")

credit_usage = Table(
    "credit_usage",
    Base.metadata,
    Column("user_id", Uuid, ForeignKey("users.id"), primary_key=True),
    Column("week", Date, primary_key=True),  # its Monday
    Column("used", Integer, nullable=False),
)
referral_accounts = Table(
    "referral_accounts",
    Base.metadata,
    Column("user_id", Uuid, ForeignKey("users.id"), primary_key=True),
    Column("code", Text, nullable=False, unique=True),
    Column("credits", Integer, nullable=False, server_default="0"),
)
referrals = Table(
    "referrals",
    Base.metadata,
    Column("referred_user_id", Uuid, ForeignKey("users.id"), primary_key=True),
    Column("referrer_user_id", Uuid, ForeignKey("users.id"), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("rewarded_at", DateTime(timezone=True)),
)


def _week() -> date:
    today = datetime.now(UTC).date()
    return today - timedelta(days=today.weekday())


async def _account(s: AsyncSession, workspace_id: uuid.UUID) -> uuid.UUID | None:
    return await s.scalar(
        select(Organization.created_by)
        .join(Workspace, Workspace.organization_id == Organization.id)
        .where(Workspace.id == workspace_id)
    )


async def _earned(s: AsyncSession, user_id: uuid.UUID) -> int:
    c = referral_accounts.c
    return await s.scalar(select(c.credits).where(c.user_id == user_id)) or 0


async def balance(workspace_id: uuid.UUID) -> dict[str, Any]:
    limit = get_settings().free_credits_per_week
    c = credit_usage.c
    async with system_session() as s:
        user_id = await _account(s, workspace_id)
        used = await s.scalar(select(c.used).where(c.user_id == user_id, c.week == _week()))
        earned = await _earned(s, user_id)
    return {
        "weekly": limit,
        "weekly_left": max(0, limit - (used or 0)),
        "earned": earned,
        "resets_on": _week() + timedelta(days=7),
    }


async def take_earned(workspace_id: uuid.UUID) -> bool:
    c = referral_accounts.c
    async with system_session() as s:
        user_id = await _account(s, workspace_id)
        row = await s.execute(
            update(referral_accounts)
            .where(c.user_id == user_id, c.credits > 0)
            .values(credits=c.credits - 1)
            .returning(c.credits)
        )
        return row.first() is not None


async def take(workspace_id: uuid.UUID) -> Literal["weekly", "earned"] | None:
    """Use one credit, a weekly one first. Says which; None when there are none."""
    limit = get_settings().free_credits_per_week
    c = credit_usage.c
    if limit > 0:
        async with system_session() as s:
            row = await s.execute(
                insert(credit_usage)
                .values(user_id=await _account(s, workspace_id), week=_week(), used=1)
                .on_conflict_do_update(
                    index_elements=[c.user_id, c.week],
                    set_={"used": c.used + 1},
                    where=c.used < limit,
                )
                .returning(c.used)
            )
            if row.first() is not None:
                return "weekly"
    return "earned" if await take_earned(workspace_id) else None


async def give_back(workspace_id: uuid.UUID, kind: str) -> None:
    """The question got no answer: it costs nothing."""
    u, a = credit_usage.c, referral_accounts.c
    async with system_session() as s:
        user_id = await _account(s, workspace_id)
        if kind == "earned":
            stmt = update(referral_accounts).where(a.user_id == user_id)
            await s.execute(stmt.values(credits=a.credits + 1))
        else:
            stmt = update(credit_usage).where(u.user_id == user_id, u.week == _week(), u.used > 0)
            await s.execute(stmt.values(used=u.used - 1))


# --- referrals ------------------------------------------------------------------------


async def referral(user_id: uuid.UUID) -> dict[str, Any]:
    """The person's referral link and what came of it."""
    a, r = referral_accounts.c, referrals.c
    async with system_session() as s:
        await s.execute(
            insert(referral_accounts)
            .values(user_id=user_id, code=secrets.token_urlsafe(8))
            .on_conflict_do_nothing(index_elements=[a.user_id])
        )
        code = await s.scalar(select(a.code).where(a.user_id == user_id))
        joined, paid = (
            await s.execute(
                select(func.count(), func.count(r.rewarded_at)).where(r.referrer_user_id == user_id)
            )
        ).one()
    return {
        "link": f"{get_settings().app_base_url.rstrip('/')}/r/{code}",
        "credits_each": get_settings().referral_credits,
        "joined": joined,
        "paid": paid,
    }


async def joined(user_id: uuid.UUID, code: str) -> None:
    """A new user signed up through somebody's link."""
    if not CODE_RE.match(code):
        return
    c = referral_accounts.c
    async with system_session() as s:
        referrer = await s.scalar(select(c.user_id).where(c.code == code))
        if referrer is not None and referrer != user_id:
            await s.execute(
                insert(referrals)
                .values(referred_user_id=user_id, referrer_user_id=referrer)
                .on_conflict_do_nothing(index_elements=[referrals.c.referred_user_id])
            )


async def reward(s: AsyncSession, workspace_id: uuid.UUID) -> None:
    """The workspace's plan was paid: give whoever referred its account the credits, once."""
    c = referrals.c
    row = await s.execute(
        update(referrals)
        .where(c.referred_user_id == await _account(s, workspace_id), c.rewarded_at.is_(None))
        .values(rewarded_at=func.now())
        .returning(c.referrer_user_id)
    )
    referrer = row.scalar()
    if referrer is None:
        return
    a = referral_accounts.c
    n = get_settings().referral_credits
    await s.execute(
        update(referral_accounts).where(a.user_id == referrer).values(credits=a.credits + n)
    )
    log.info("referral rewarded", extra={"user_id": str(referrer), "credits": n})
