"""The per-request database user that row-level security policies (migrations 0021 and 0041) key on.

Off unless RLS_ENFORCE is true. When on, the user is re-applied at the start of every transaction
(SET LOCAL ends with each commit), so a request cannot lose the restriction half way through.
Work that legitimately touches other people's rows uses `system_access`.
"""
from __future__ import annotations

import uuid
from contextlib import asynccontextmanager

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import settings

_KEY = "rls_user"
_SET = text("SELECT set_config('app.user_id', :uid, true)")      # SET LOCAL cannot take a bind parameter


@event.listens_for(Session, "after_begin")
def _apply_on_each_transaction(session, transaction, connection) -> None:
    user_id = session.info.get(_KEY)
    if user_id:
        connection.execute(_SET, {"uid": user_id})


async def set_rls_user(db: AsyncSession, user_id: uuid.UUID) -> None:
    if not settings.RLS_ENFORCE:
        return
    db.info[_KEY] = str(user_id)
    await db.execute(_SET, {"uid": str(user_id)})          # a failure here fails the request: never run unrestricted


async def lift_rls(db: AsyncSession) -> None:
    """For the rest of this request (verified administrators)."""
    if getattr(db, "info", {}).pop(_KEY, None) is not None:
        await db.execute(_SET, {"uid": ""})


@asynccontextmanager
async def system_access(db: AsyncSession):
    """Temporarily unrestricted, for a narrow operation that the caller has already authorised."""
    previous = getattr(db, "info", {}).get(_KEY)
    await lift_rls(db)
    try:
        yield
    finally:
        if previous is not None:
            db.info[_KEY] = previous
            await db.execute(_SET, {"uid": previous})
