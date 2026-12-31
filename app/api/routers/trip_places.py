"""Places the travellers save for the whole group. Members see them; editors add; the sharer or an editor removes."""
from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user
from app.core.constants import PlaceCategory
from app.core.exceptions import NotFoundError, ValidationAppError
from app.db.models.saved_place import SavedPlace
from app.db.models.user import User
from app.db.session import get_db
from app.modules.trips.service import TripService

router = APIRouter(prefix="/trips", tags=["trips"])
MAX_PLACES = 200


class SharedPlaceBody(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    category: PlaceCategory = PlaceCategory.OTHER
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)
    notes: Optional[str] = Field(default=None, max_length=1000)


class SharedPlaceResponse(BaseModel):
    id: uuid.UUID
    name: str
    category: PlaceCategory
    latitude: float
    longitude: float
    notes: Optional[str] = None
    shared_by: str
    mine: bool


def _out(place: SavedPlace, name: str, user_id: uuid.UUID) -> SharedPlaceResponse:
    return SharedPlaceResponse(id=place.id, name=place.name, category=place.category, latitude=place.latitude,
                               longitude=place.longitude, notes=place.notes, shared_by=name, mine=place.user_id == user_id)


@router.get("/{trip_id}/shared-places", response_model=list[SharedPlaceResponse])
async def list_shared(trip_id: uuid.UUID, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await TripService(db).get_trip_authorized(trip_id=trip_id, user_id=current_user.id)
    rows = await db.execute(
        select(SavedPlace, User.first_name).join(User, User.id == SavedPlace.user_id)
        .where(SavedPlace.trip_id == trip_id, SavedPlace.shared_with_trip.is_(True)).order_by(SavedPlace.created_at))
    return [_out(p, name, current_user.id) for p, name in rows.all()]


@router.post("/{trip_id}/shared-places", response_model=SharedPlaceResponse, status_code=status.HTTP_201_CREATED)
async def share_place(trip_id: uuid.UUID, payload: SharedPlaceBody,
                      current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await TripService(db).get_trip_authorized(trip_id=trip_id, user_id=current_user.id, require_editor=True)
    same = (SavedPlace.trip_id == trip_id, SavedPlace.shared_with_trip.is_(True))
    if await db.scalar(select(SavedPlace.id).where(*same, SavedPlace.name == payload.name,
                                                    func.abs(SavedPlace.latitude - payload.latitude) < 0.001)):
        raise ValidationAppError("That place is already on the group's list.")
    if await db.scalar(select(func.count()).select_from(SavedPlace).where(*same)) >= MAX_PLACES:
        raise ValidationAppError("The group's list is full.")
    place = SavedPlace(user_id=current_user.id, trip_id=trip_id, shared_with_trip=True, source="trip", **payload.model_dump())
    db.add(place)
    await db.commit()
    return _out(place, current_user.first_name, current_user.id)


@router.delete("/{trip_id}/shared-places/{place_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unshare(trip_id: uuid.UUID, place_id: uuid.UUID,
                  current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Takes it off the group's list. It stays in the saved places of whoever added it."""
    await TripService(db).get_trip_authorized(trip_id=trip_id, user_id=current_user.id)
    place = await db.get(SavedPlace, place_id)
    if place is None or place.trip_id != trip_id or not place.shared_with_trip:
        raise NotFoundError("Place not found.")
    if place.user_id != current_user.id:
        await TripService(db).get_trip_authorized(trip_id=trip_id, user_id=current_user.id, require_editor=True)
    place.shared_with_trip = False
    await db.commit()
