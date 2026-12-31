"""Operators manage terminals and timetables; travellers search journeys across operators."""
from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, rate_limit
from app.core.exceptions import NotFoundError, ValidationAppError
from app.db.models.business import Booking, Business, Listing
from app.db.models.transport import Departure, Terminal
from app.db.models.user import User
from app.db.session import get_db
from app.modules.business import rules
from app.modules.business.service import BusinessService
from app.modules.transport.planner import Service, journeys, summarise

router = APIRouter(prefix="/transport", tags=["transport"])


class TerminalBody(BaseModel):
    name: str = Field(..., min_length=2, max_length=160)
    city: str = Field(..., min_length=1, max_length=120)
    country: str = Field(..., min_length=2, max_length=80)
    address: Optional[str] = Field(default=None, max_length=255)

    @field_validator("name", "city", "country")
    @classmethod
    def trimmed(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("This cannot be blank.")
        return value.strip()


class TerminalResponse(TerminalBody):
    id: uuid.UUID
    model_config = {"from_attributes": True}


class DepartureBody(BaseModel):
    origin_id: uuid.UUID
    destination_id: uuid.UUID
    departs_at: time
    duration_minutes: int = Field(..., ge=10, le=60 * 72)
    weekdays: list[int] = Field(..., min_length=1, max_length=7)
    fare_minor: int = Field(..., ge=0, le=10**10)
    currency: str = Field(default="NGN", pattern=r"^[A-Z]{3}$")
    seats: int = Field(..., ge=1, le=1000)
    vehicle: Optional[str] = Field(default=None, max_length=120)
    luggage: Optional[str] = Field(default=None, max_length=300)
    instant: bool = False
    active: bool = True
    free_cancel_days: Optional[int] = Field(default=None, ge=0, le=60)

    @field_validator("weekdays")
    @classmethod
    def valid_days(cls, value: list[int]) -> list[int]:
        if any(d < 0 or d > 6 for d in value):
            raise ValueError("Days run from 0 (Monday) to 6 (Sunday).")
        return sorted(set(value))


class DepartureResponse(DepartureBody):
    id: uuid.UUID
    listing_id: uuid.UUID
    title: str


def _out(d: Departure, listing: Listing) -> DepartureResponse:
    return DepartureResponse(
        id=d.id, listing_id=listing.id, title=listing.title, origin_id=d.origin_id, destination_id=d.destination_id,
        departs_at=d.departs_at, duration_minutes=d.duration_minutes, weekdays=d.weekdays, fare_minor=listing.price_minor,
        currency=listing.currency, seats=listing.quantity, vehicle=d.vehicle, luggage=d.luggage, instant=d.instant,
        active=listing.active, free_cancel_days=listing.free_cancel_days)


async def _operator(db: AsyncSession, business_id: uuid.UUID, user_id: uuid.UUID, role: str = "manager") -> Business:
    business, _ = await BusinessService(db).require(business_id, user_id, role)
    if business.kind != "transport":
        raise ValidationAppError("Only transport businesses have timetables.")
    return business


@router.get("/operators/{business_id}/terminals", response_model=list[TerminalResponse])
async def terminals(business_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await _operator(db, business_id, user.id, "staff")
    return list((await db.execute(select(Terminal).where(Terminal.business_id == business_id).order_by(Terminal.city, Terminal.name))).scalars())


@router.post("/operators/{business_id}/terminals", response_model=TerminalResponse, status_code=status.HTTP_201_CREATED)
async def add_terminal(business_id: uuid.UUID, payload: TerminalBody, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await _operator(db, business_id, user.id)
    if await db.scalar(select(func.count()).select_from(Terminal).where(Terminal.business_id == business_id)) >= 100:
        raise ValidationAppError("That is the most terminals one operator can have.")
    terminal = Terminal(business_id=business_id, **payload.model_dump())
    db.add(terminal)
    await db.commit()
    return terminal


@router.get("/operators/{business_id}/departures", response_model=list[DepartureResponse])
async def departures(business_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await _operator(db, business_id, user.id, "staff")
    rows = await db.execute(select(Departure, Listing).join(Listing, Listing.id == Departure.listing_id)
                            .where(Departure.business_id == business_id).order_by(Departure.departs_at))
    return [_out(d, x) for d, x in rows.all()]


async def _save(db: AsyncSession, business_id: uuid.UUID, payload: DepartureBody, departure: Optional[Departure]) -> DepartureResponse:
    ends = {t.id: t for t in (await db.execute(select(Terminal).where(
        Terminal.business_id == business_id, Terminal.id.in_((payload.origin_id, payload.destination_id))))).scalars()}
    if len(ends) != 2:
        raise ValidationAppError("Choose two different terminals of yours.")
    a, b = ends[payload.origin_id], ends[payload.destination_id]
    listing = await db.get(Listing, departure.listing_id, with_for_update=True) if departure else Listing(business_id=business_id)
    listing.title = f"{a.city} to {b.city}, {payload.departs_at:%H:%M}"[:160]
    listing.category, listing.price_unit, listing.capacity = "departure", "person", 1
    listing.price_minor, listing.currency, listing.quantity = payload.fare_minor, payload.currency, payload.seats
    listing.active, listing.free_cancel_days, listing.description = payload.active, payload.free_cancel_days, payload.luggage
    if departure is None:
        listing.image_urls, listing.closed_dates = [], []
        db.add(listing)
        await db.flush()
        departure = Departure(listing_id=listing.id, business_id=business_id)
        db.add(departure)
    for field in ("origin_id", "destination_id", "departs_at", "duration_minutes", "weekdays", "vehicle", "luggage", "instant"):
        setattr(departure, field, getattr(payload, field))
    await db.commit()
    return _out(departure, listing)


@router.post("/operators/{business_id}/departures", response_model=DepartureResponse, status_code=status.HTTP_201_CREATED)
async def add_departure(business_id: uuid.UUID, payload: DepartureBody, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await _operator(db, business_id, user.id)
    if await db.scalar(select(func.count()).select_from(Departure).where(Departure.business_id == business_id)) >= 500:
        raise ValidationAppError("That is the most departures one operator can have.")
    return await _save(db, business_id, payload, None)


@router.put("/operators/{business_id}/departures/{departure_id}", response_model=DepartureResponse)
async def change_departure(business_id: uuid.UUID, departure_id: uuid.UUID, payload: DepartureBody,
                           user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await _operator(db, business_id, user.id)
    departure = await db.get(Departure, departure_id)
    if departure is None or departure.business_id != business_id:
        raise NotFoundError("Departure not found.")
    return await _save(db, business_id, payload, departure)


@router.get("/operators/{business_id}/manifest")
async def manifest(business_id: uuid.UUID, on: date, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Who is travelling on each departure that day."""
    await _operator(db, business_id, user.id, "staff")
    rows = await db.execute(
        select(Listing.title, Listing.quantity, Booking.reference, Booking.units, Booking.status, User.first_name, User.last_name)
        .join(Departure, Departure.listing_id == Listing.id).join(Booking, Booking.listing_id == Listing.id)
        .outerjoin(User, User.id == Booking.customer_id)
        .where(Departure.business_id == business_id, Booking.start_date == on, Booking.status.in_(rules.HOLDS_INVENTORY + ("completed",)))
        .order_by(Departure.departs_at, Booking.created_at))
    out: dict[str, dict] = {}
    for title, seats, reference, units, state, first, last in rows.all():
        row = out.setdefault(title, {"title": title, "seats": seats, "booked": 0, "passengers": []})
        row["booked"] += units
        row["passengers"].append({"name": " ".join(filter(None, (first, last))) or "Traveller", "seats": units, "reference": reference, "status": state})
    return {"departures": list(out.values())}


@router.get("/journeys", dependencies=[Depends(rate_limit(bucket="transport:journeys", max_requests=120, window_seconds=600))])
async def search_journeys(
    origin: str = Query(..., min_length=2, max_length=120),
    destination: str = Query(..., min_length=2, max_length=120),
    on: date = Query(...),
    passengers: int = Query(default=1, ge=1, le=50),
    sort: Literal["fastest", "cheapest", "earliest"] = "earliest",
    db: AsyncSession = Depends(get_db),
):
    if on < date.today():
        raise ValidationAppError("Choose a date from today onwards.")
    a_end, b_end = Terminal.__table__.alias("a"), Terminal.__table__.alias("b")
    rows = (await db.execute(
        select(Departure, Listing, Business.name, Business.slug,
               a_end.c.city, a_end.c.country, a_end.c.name, b_end.c.city, b_end.c.country, b_end.c.name)
        .join(Listing, Listing.id == Departure.listing_id).join(Business, Business.id == Departure.business_id)
        .join(a_end, a_end.c.id == Departure.origin_id).join(b_end, b_end.c.id == Departure.destination_id)
        .where(Business.status == "approved", Listing.active.is_(True)).limit(2000))).all()

    # Seats already promised on the days this search can reach; unpaid holds lapse as they do everywhere.
    stale = datetime.now(timezone.utc) - timedelta(hours=rules.HOLD_HOURS)
    taken: dict[uuid.UUID, dict] = {}
    for listing_id, day, seats in (await db.execute(
            select(Booking.listing_id, Booking.start_date, func.sum(Booking.units))
            .where(Booking.start_date.between(on, on + timedelta(days=4)), Booking.status.in_(rules.HOLDS_INVENTORY),
                   (Booking.status != "awaiting_payment") | (Booking.updated_at > stale))
            .group_by(Booking.listing_id, Booking.start_date))).all():
        taken.setdefault(listing_id, {})[day] = int(seats)

    details, services = {}, []
    for d, x, operator, slug, from_city, from_country, from_name, to_city, to_country, to_name in rows:
        services.append(Service(str(d.id), from_city, from_country, to_city, to_country, d.departs_at, d.duration_minutes,
                                tuple(d.weekdays), tuple(x.closed_dates or []), x.price_minor, x.currency, x.quantity, taken.get(x.id, {})))
        details[str(d.id)] = {"listing_id": x.id, "operator": operator, "slug": slug, "from_terminal": from_name, "to_terminal": to_name,
                              "vehicle": d.vehicle, "luggage": d.luggage, "instant": d.instant}

    found = journeys(services, origin, destination, on, passengers, now=datetime.now())
    out = [{**summarise(path, passengers), "legs": [
        {**details[leg.service.key], "from": leg.service.origin, "to": leg.service.destination, "departs": leg.departs, "arrives": leg.arrives,
         "price_minor": leg.service.price_minor * passengers, "currency": leg.service.currency} for leg in path]} for path in found]
    if sort == "fastest":
        out.sort(key=lambda j: j["minutes"])
    elif sort == "cheapest":
        out.sort(key=lambda j: (j["totals"][0]["currency"], sum(t["amount_minor"] for t in j["totals"])))
    return {"journeys": out}
