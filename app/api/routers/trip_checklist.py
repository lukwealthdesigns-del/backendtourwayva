"""Packing and to-do lists shared by a trip. Members read; editors change."""
from __future__ import annotations

import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user
from app.core.exceptions import NotFoundError, ValidationAppError
from app.db.models.trip import TripChecklistItem
from app.db.models.user import User
from app.db.session import get_db
from app.modules.trips.service import TripService

router = APIRouter(prefix="/trips", tags=["trips"])
MAX_ITEMS = 300


class ChecklistCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    kind: Literal["packing", "todo"] = "packing"

    @field_validator("title")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Write something first.")
        return value.strip()


class ChecklistUpdate(BaseModel):
    done: bool


class ChecklistResponse(BaseModel):
    id: uuid.UUID
    kind: str
    title: str
    done: bool
    added_by: Optional[uuid.UUID] = None

    model_config = {"from_attributes": True}


async def _editable(db: AsyncSession, item_id: uuid.UUID, user_id: uuid.UUID) -> TripChecklistItem:
    item = await db.get(TripChecklistItem, item_id)
    if item is None:
        raise NotFoundError("Checklist item not found.")
    await TripService(db).get_trip_authorized(trip_id=item.trip_id, user_id=user_id, require_editor=True)
    return item


@router.get("/{trip_id}/checklist", response_model=list[ChecklistResponse])
async def list_checklist(trip_id: uuid.UUID, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await TripService(db).get_trip_authorized(trip_id=trip_id, user_id=current_user.id)
    rows = await db.execute(select(TripChecklistItem).where(TripChecklistItem.trip_id == trip_id)
                            .order_by(TripChecklistItem.created_at, TripChecklistItem.id))
    return rows.scalars().all()


@router.post("/{trip_id}/checklist", response_model=ChecklistResponse, status_code=status.HTTP_201_CREATED)
async def add_to_checklist(trip_id: uuid.UUID, payload: ChecklistCreate,
                           current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await TripService(db).get_trip_authorized(trip_id=trip_id, user_id=current_user.id, require_editor=True)
    count = await db.scalar(select(func.count()).select_from(TripChecklistItem).where(TripChecklistItem.trip_id == trip_id))
    if count >= MAX_ITEMS:
        raise ValidationAppError("This list is full.")
    item = TripChecklistItem(trip_id=trip_id, kind=payload.kind, title=payload.title, added_by=current_user.id)
    db.add(item)
    await db.commit()
    return item


@router.patch("/checklist/{item_id}", response_model=ChecklistResponse)
async def tick_checklist_item(item_id: uuid.UUID, payload: ChecklistUpdate,
                              current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    item = await _editable(db, item_id, current_user.id)
    item.done = payload.done
    await db.commit()
    await db.refresh(item)
    return item


@router.delete("/checklist/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_checklist_item(item_id: uuid.UUID, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    item = await _editable(db, item_id, current_user.id)
    await db.delete(item)
    await db.commit()
