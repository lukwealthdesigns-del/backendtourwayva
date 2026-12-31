"""
Joining departures into journeys. Pure functions.

Times are each terminal's local time and durations come from the operator, so a journey that crosses
a time zone can be off by that difference. Legs are booked separately: a missed connection is not protected.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Optional, Sequence

MIN_TRANSFER = timedelta(minutes=45)
TIGHT_TRANSFER = timedelta(minutes=120)
MAX_WAIT = timedelta(hours=24)
MAX_LEGS = 3


@dataclass(frozen=True)
class Service:
    key: str
    origin: str                  # city
    origin_country: str
    destination: str
    destination_country: str
    departs_at: time
    duration_minutes: int
    weekdays: tuple[int, ...]
    closed: tuple[str, ...]
    price_minor: int
    currency: str
    seats: int
    taken: dict                  # {date: seats already promised}


@dataclass(frozen=True)
class Leg:
    service: Service
    departs: datetime
    arrives: datetime


def _next_departure(s: Service, after: datetime, passengers: int) -> Optional[Leg]:
    for offset in range(0, 3):
        day = after.date() + timedelta(days=offset)
        departs = datetime.combine(day, s.departs_at)
        if departs < after or day.weekday() not in s.weekdays or day.isoformat() in s.closed:
            continue
        if s.seats - s.taken.get(day, 0) < passengers:
            continue
        return Leg(s, departs, departs + timedelta(minutes=s.duration_minutes))
    return None


def journeys(services: Sequence[Service], origin: str, destination: str, day: date, passengers: int = 1,
             *, now: Optional[datetime] = None, limit: int = 20) -> list[list[Leg]]:
    """Every way from origin to destination leaving on `day`, up to MAX_LEGS legs, never revisiting a city."""
    start, goal = origin.strip().lower(), destination.strip().lower()
    by_city: dict[str, list[Service]] = {}
    for s in services:
        by_city.setdefault(s.origin.lower(), []).append(s)
    found: list[list[Leg]] = []

    def walk(city: str, path: list[Leg], seen: set[str]) -> None:
        if len(found) >= 200:
            return
        for s in by_city.get(city, []):
            nxt = s.destination.lower()
            if nxt in seen:
                continue
            if not path:
                earliest = datetime.combine(day, time.min)
                if now and now.date() == day:
                    earliest = now + timedelta(minutes=30)
                leg = _next_departure(s, earliest, passengers)
                if leg is None or leg.departs.date() != day:
                    continue
            else:
                leg = _next_departure(s, path[-1].arrives + MIN_TRANSFER, passengers)
                if leg is None or leg.departs - path[-1].arrives > MAX_WAIT:
                    continue
            if nxt == goal:
                found.append(path + [leg])
            elif len(path) + 1 < MAX_LEGS:
                walk(nxt, path + [leg], seen | {nxt})

    walk(start, [], {start})
    found.sort(key=lambda p: (p[-1].arrives, len(p)))
    return found[:limit]


def summarise(path: list[Leg], passengers: int) -> dict:
    totals: dict[str, int] = {}
    for leg in path:
        totals[leg.service.currency] = totals.get(leg.service.currency, 0) + leg.service.price_minor * passengers
    waits = [b.departs - a.arrives for a, b in zip(path, path[1:])]
    countries = {c.lower() for leg in path for c in (leg.service.origin_country, leg.service.destination_country)}
    return {
        "minutes": int((path[-1].arrives - path[0].departs).total_seconds() // 60),
        "totals": [{"currency": c, "amount_minor": v} for c, v in totals.items()],
        "tight_connection": any(w < TIGHT_TRANSFER for w in waits),
        "waits": [int(w.total_seconds() // 60) for w in waits],
        "international": len(countries) > 1,
    }
