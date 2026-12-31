"""The trip as one place: marketplace bookings that fall in it, and importing confirmations."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, rate_limit
from app.db.models.business import Booking
from app.db.models.user import User
from app.db.session import get_db
from app.modules.business.schemas import BookingResponse
from app.modules.business.service import BusinessService
from app.modules.trips.booking_import import propose
from app.modules.trips.service import TripService

router = APIRouter(prefix="/trips", tags=["trips"])


class ImportRequest(BaseModel):
    text: str = Field(..., min_length=20, max_length=20_000)


@router.get("/{trip_id}/bookings", response_model=list[BookingResponse])
async def trip_bookings(trip_id: uuid.UUID, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """The signed-in person's own bookings whose dates fall in this trip. Other members' bookings stay private."""
    trip = await TripService(db).get_trip_authorized(trip_id=trip_id, user_id=current_user.id)
    rows = await db.execute(select(Booking).where(
        Booking.customer_id == current_user.id, Booking.start_date <= trip.end_date, Booking.end_date >= trip.start_date,
        Booking.status.not_in(("cancelled", "expired", "failed"))).order_by(Booking.start_date))
    return await BusinessService(db).present(list(rows.scalars()), as_business=False)


@router.post("/{trip_id}/import",
             dependencies=[Depends(rate_limit(bucket="trip:import", max_requests=20, window_seconds=3600, per="user"))])
async def import_booking(trip_id: uuid.UUID, payload: ImportRequest,
                         current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await TripService(db).get_trip_authorized(trip_id=trip_id, user_id=current_user.id, require_editor=True)
    return {"proposals": await propose(payload.text)}
