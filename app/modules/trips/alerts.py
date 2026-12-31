"""
Tell travellers about flight changes and rough weather before and during a trip.

Runs on a schedule. Each distinct change is announced once. Uses only what the providers report.
"""
from __future__ import annotations

import re
import uuid
from datetime import date, timedelta
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.constants import NotificationType
from app.core.logging import get_logger
from app.db.models.business import Booking, BookingEvent, Listing
from app.db.models.transport import Departure, Terminal
from app.db.models.trip import Trip, TripAlert, TripDay, TripItem, TripMember

logger = get_logger(__name__)

FLIGHT_NUMBER = re.compile(r"\b([A-Z]{2}|[A-Z]\d|\d[A-Z])\s?(\d{1,4})\b")
ROUGH = ("thunder", "storm", "heavy rain", "torrential", "snow", "blizzard", "hurricane", "cyclone", "flood", "freezing")


def flight_number(*texts: Optional[str]) -> Optional[str]:
    for text in texts:
        match = FLIGHT_NUMBER.search(text or "")
        if match:
            return match.group(1) + match.group(2)
    return None


def flight_alert(status: dict) -> Optional[tuple[str, str]]:
    """(dedupe key, message), or None when there is nothing to say."""
    state = status.get("status")
    name, day = status["flight_iata"], status.get("flight_date") or ""
    if state in ("cancelled", "diverted", "incident"):
        return f"flight:{name}:{day}:{state}", f"Flight {name} is reported {state}. Check with your airline."
    delay = (status.get("departure") or {}).get("delay_minutes") or 0
    if delay >= 30:
        return f"flight:{name}:{day}:delay{delay // 60}", f"Flight {name} is delayed by about {delay} minutes."
    return None


def weather_alert(day) -> Optional[tuple[str, str]]:
    rough = next((w for w in ROUGH if w in (day.condition or "").lower()), None)
    if rough is None:
        return None
    return f"weather:{day.date}", f"{day.condition} expected on {day.date}. Check your outdoor plans."


class TripAlerts:
    def __init__(self, db: AsyncSession, flights=None, weather=None):
        self.db = db
        if flights is None and settings.AVIATIONSTACK_API_KEY:
            from app.providers.flight_status.aviationstack_provider import AviationstackProvider

            flights = AviationstackProvider()
        self.flights = flights
        if weather is None:
            from app.modules.weather.service import WeatherService

            weather = WeatherService()
        self.weather = weather

    async def run(self, today: Optional[date] = None) -> dict:
        today = today or date.today()
        trips = (await self.db.execute(select(Trip).where(Trip.start_date <= today + timedelta(days=2), Trip.end_date >= today).limit(500))).scalars().all()
        reminded = await self.departure_reminders(today)
        sent = 0
        for trip_id, title in [(t.id, t.title) for t in trips]:
            try:
                sent += await self._trip(trip_id, title, today)
            except Exception as exc:  # noqa: BLE001 - one trip's problem must not stop the rest
                await self.db.rollback()
                logger.warning("trip_alerts_failed", trip_id=str(trip_id), error=str(exc))
        return {"trips": len(trips), "alerts": sent, "departure_reminders": reminded}

    async def departure_reminders(self, today: date) -> int:
        """The day before (or the day of) a confirmed journey: when and where to be. Once per booking."""
        rows = (await self.db.execute(
            select(Booking.id, Booking.customer_id, Booking.reference, Listing.title, Terminal.name)
            .join(Departure, Departure.listing_id == Booking.listing_id).join(Listing, Listing.id == Booking.listing_id)
            .join(Terminal, Terminal.id == Departure.origin_id)
            .where(Booking.status == "confirmed", Booking.start_date.between(today, today + timedelta(days=1)),
                   Booking.customer_id.is_not(None),
                   ~select(BookingEvent.id).where(BookingEvent.booking_id == Booking.id, BookingEvent.kind == "remind").exists())
            .limit(500))).all()
        from app.modules.notifications.service import NotificationService

        for booking_id, customer_id, reference, title, terminal in rows:
            self.db.add(BookingEvent(booking_id=booking_id, kind="remind", text="departure reminder"))
            await self.db.commit()
            await NotificationService(self.db).notify(
                user_id=customer_id, notification_type=NotificationType.SYSTEM_ANNOUNCEMENT, title="Your journey is coming up",
                body=f"{title} from {terminal}. Booking {reference}. Arrive early with your ticket."[:500], link="/app/bookings")
        return len(rows)

    async def _trip(self, trip_id: uuid.UUID, title: str, today: date) -> int:
        rows = (await self.db.execute(
            select(TripItem, TripDay.date).join(TripDay, TripDay.id == TripItem.trip_day_id).where(TripDay.trip_id == trip_id))).all()
        soon = {today, today + timedelta(days=1)}
        found: list[tuple[str, str]] = []
        if self.flights is not None:
            for item, day in rows:
                if getattr(item.item_type, "value", item.item_type) == "flight" and day in soon:
                    number = flight_number(item.title, item.notes)
                    if number:
                        status = await self._safe(self.flights.get_status(flight_iata=number, flight_date=day.isoformat()))
                        if status and status.get("flight_date") == day.isoformat():
                            found.append(flight_alert(status))
        place = next((i for i, _ in rows if i.latitude is not None and i.longitude is not None), None)
        if place is not None:
            forecast = await self._safe(self.weather.get_forecast(place.latitude, place.longitude, 3))
            wanted = {d.isoformat() for d in soon}
            found += [weather_alert(d) for d in (forecast.days if forecast else []) if str(d.date) in wanted]
        sent = 0
        for alert in filter(None, found):
            sent += await self._send(trip_id, title, *alert)
        return sent

    async def _safe(self, call):
        try:
            return await call
        except Exception as exc:  # noqa: BLE001
            logger.warning("trip_alert_lookup_failed", error=str(exc))
            return None

    async def _send(self, trip_id: uuid.UUID, title: str, key: str, message: str) -> int:
        if await self.db.scalar(select(TripAlert.id).where(TripAlert.trip_id == trip_id, TripAlert.key == key)):
            return 0
        self.db.add(TripAlert(trip_id=trip_id, key=key))
        await self.db.commit()
        from app.modules.notifications.service import NotificationService

        members = (await self.db.execute(select(TripMember.user_id).where(TripMember.trip_id == trip_id))).scalars().all()
        for user_id in members:
            await NotificationService(self.db).notify(user_id=user_id, notification_type=NotificationType.SYSTEM_ANNOUNCEMENT,
                                                      title=title[:120], body=message, link=f"/app/trips/{trip_id}")
        return 1
