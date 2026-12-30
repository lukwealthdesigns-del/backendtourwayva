"""Sections the travellers add to a trip themselves. Members read; editors change."""
from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user
from app.core.exceptions import NotFoundError, ValidationAppError
from app.db.models.trip import TripSection
from app.db.models.user import User
from app.db.session import get_db
from app.modules.trips.service import TripService

router = APIRouter(prefix="/trips", tags=["trips"])
MAX_SECTIONS = 40


class SectionBody(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    notes: Optional[str] = Field(default=None, max_length=4000)
    location_name: Optional[str] = Field(default=None, max_length=255)
    image_url: Optional[str] = Field(default=None, max_length=500, pattern=r"^https://")

    @field_validator("title")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Give the section a title.")
        return value.strip()


class SectionResponse(SectionBody):
    id: uuid.UUID

    model_config = {"from_attributes": True}


async def _editable(db: AsyncSession, section_id: uuid.UUID, user_id: uuid.UUID) -> TripSection:
    section = await db.get(TripSection, section_id)
    if section is None:
        raise NotFoundError("Section not found.")
    await TripService(db).get_trip_authorized(trip_id=section.trip_id, user_id=user_id, require_editor=True)
    return section


@router.get("/{trip_id}/sections", response_model=list[SectionResponse])
async def list_sections(trip_id: uuid.UUID, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await TripService(db).get_trip_authorized(trip_id=trip_id, user_id=current_user.id)
    rows = await db.execute(select(TripSection).where(TripSection.trip_id == trip_id).order_by(TripSection.created_at, TripSection.id))
    return rows.scalars().all()


@router.post("/{trip_id}/sections", response_model=SectionResponse, status_code=status.HTTP_201_CREATED)
async def add_section(trip_id: uuid.UUID, payload: SectionBody,
                      current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await TripService(db).get_trip_authorized(trip_id=trip_id, user_id=current_user.id, require_editor=True)
    if await db.scalar(select(func.count()).select_from(TripSection).where(TripSection.trip_id == trip_id)) >= MAX_SECTIONS:
        raise ValidationAppError("This trip has the most sections it can hold.")
    section = TripSection(trip_id=trip_id, **payload.model_dump())
    db.add(section)
    await db.commit()
    return section


@router.put("/sections/{section_id}", response_model=SectionResponse)
async def change_section(section_id: uuid.UUID, payload: SectionBody,
                         current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    section = await _editable(db, section_id, current_user.id)
    for key, value in payload.model_dump().items():
        setattr(section, key, value)
    await db.commit()
    await db.refresh(section)
    return section


@router.delete("/sections/{section_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_section(section_id: uuid.UUID, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    section = await _editable(db, section_id, current_user.id)
    await db.delete(section)
    await db.commit()
