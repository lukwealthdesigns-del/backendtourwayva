"""Admin access to user content: full profiles (editable), moments with their photos and videos, comments, trips and Companion threads.

Permissions: users:view / users:edit for profiles, content:view to look at content, content:moderate to remove or restore it. Every action
(and every look at private trips or Companion threads) is written to the audit log by AdminContentService.
"""
from __future__ import annotations

import uuid
from typing import Any, Optional

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_client_ip, get_current_user, rate_limit
from app.db.models.user import User
from app.db.session import get_db
from app.modules.admin.content_service import AdminContentService

router = APIRouter(
    prefix="/admin", tags=["Admin: Content"],
    dependencies=[Depends(rate_limit(bucket="admin:content", max_requests=240, window_seconds=60, per="user"))],
)


class AdminUserEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    first_name: Optional[str] = Field(default=None, max_length=100)
    last_name: Optional[str] = Field(default=None, max_length=100)
    username: Optional[str] = Field(default=None, max_length=20)
    phone_number: Optional[str] = Field(default=None, max_length=32, description="blank clears it")
    country: Optional[str] = Field(default=None, max_length=2)
    language: Optional[str] = Field(default=None, max_length=10)
    currency: Optional[str] = Field(default=None, max_length=3)
    timezone: Optional[str] = Field(default=None, max_length=64)
    reason: Optional[str] = Field(default=None, max_length=500)


class ReasonBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: Optional[str] = Field(default=None, max_length=500)


class MomentAction(ReasonBody):
    action: str = Field(pattern="^(remove|restore)$")


def _svc(db: AsyncSession) -> AdminContentService:
    return AdminContentService(db)


# ---- users
@router.get("/users/{user_id}/profile")
async def user_profile(user_id: uuid.UUID, me: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    return await _svc(db).user_profile(actor_id=me.id, user_id=user_id)


@router.patch("/users/{user_id}/profile")
async def edit_user(user_id: uuid.UUID, payload: AdminUserEdit, me: User = Depends(get_current_user), ip: Optional[str] = Depends(get_client_ip), db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    changes = payload.model_dump(exclude_unset=True, exclude={"reason"})
    return await _svc(db).update_user(actor_id=me.id, user_id=user_id, changes=changes, reason=payload.reason, ip=ip)


@router.delete("/users/{user_id}/avatar")
async def remove_user_avatar(user_id: uuid.UUID, payload: ReasonBody, me: User = Depends(get_current_user), ip: Optional[str] = Depends(get_client_ip), db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    return await _svc(db).remove_avatar(actor_id=me.id, user_id=user_id, reason=payload.reason, ip=ip)


# ---- moments, comments
@router.get("/content/moments")
async def list_moments(
    user_id: Optional[uuid.UUID] = None, status: Optional[str] = Query(default=None, pattern="^(pending|published|held|removed)$"), q: Optional[str] = Query(default=None, max_length=100),
    limit: int = Query(default=20, ge=1, le=100), offset: int = Query(default=0, ge=0), me: User = Depends(get_current_user), db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await _svc(db).list_moments(actor_id=me.id, user_id=user_id, status=status, q=q, limit=limit, offset=offset)


@router.get("/content/moments/{moment_id}")
async def get_moment(moment_id: uuid.UUID, me: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    return await _svc(db).get_moment(actor_id=me.id, moment_id=moment_id)


@router.post("/content/moments/{moment_id}/state")
async def set_moment_state(moment_id: uuid.UUID, payload: MomentAction, me: User = Depends(get_current_user), ip: Optional[str] = Depends(get_client_ip), db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    return await _svc(db).set_moment_state(actor_id=me.id, moment_id=moment_id, action=payload.action, reason=payload.reason, ip=ip)


@router.delete("/content/comments/{comment_id}", status_code=204, response_class=Response)
async def remove_comment(comment_id: uuid.UUID, payload: ReasonBody, me: User = Depends(get_current_user), ip: Optional[str] = Depends(get_client_ip), db: AsyncSession = Depends(get_db)) -> Response:
    await _svc(db).remove_comment(actor_id=me.id, comment_id=comment_id, reason=payload.reason, ip=ip)
    return Response(status_code=204)


# ---- private content (each read is audit-logged)
@router.get("/content/users/{user_id}/trips")
async def user_trips(user_id: uuid.UUID, limit: int = Query(default=20, ge=1, le=100), offset: int = Query(default=0, ge=0), me: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    return await _svc(db).list_trips(actor_id=me.id, user_id=user_id, limit=limit, offset=offset)


@router.get("/content/trips/{trip_id}")
async def trip_detail(trip_id: uuid.UUID, me: User = Depends(get_current_user), ip: Optional[str] = Depends(get_client_ip), db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    return await _svc(db).get_trip(actor_id=me.id, trip_id=trip_id, ip=ip)


@router.get("/content/users/{user_id}/conversations")
async def user_conversations(user_id: uuid.UUID, limit: int = Query(default=20, ge=1, le=100), offset: int = Query(default=0, ge=0), me: User = Depends(get_current_user), ip: Optional[str] = Depends(get_client_ip), db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    return await _svc(db).list_conversations(actor_id=me.id, user_id=user_id, limit=limit, offset=offset, ip=ip)


@router.get("/content/conversations/{conversation_id}")
async def conversation_detail(conversation_id: uuid.UUID, limit: int = Query(default=200, ge=1, le=500), me: User = Depends(get_current_user), ip: Optional[str] = Depends(get_client_ip), db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    return await _svc(db).get_conversation(actor_id=me.id, conversation_id=conversation_id, limit=limit, ip=ip)
