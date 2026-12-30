"""
Reordering a day's stops, and suggesting a shorter walking/driving order. Pure logic.

A day keeps its time slots: when stops change places, the times stay where they are and
the stops move into them. Flights and transport keep their own times (they are booked
for a moment), and are never moved by the optimiser.
"""
from __future__ import annotations

import math
from typing import Optional, Sequence

FIXED_TIME = {"flight", "transport"}
FIXED_PLACE = {"flight", "transport", "hotel", "note"}


def _kind(item) -> str:
    return getattr(item.item_type, "value", item.item_type)


def display_order(items: Sequence) -> list:
    """The order the app shows: morning, afternoon, evening, untimed; sort_order inside each."""
    def period(item) -> int:
        t = item.start_time
        return 3 if t is None else 0 if t.hour < 12 else 1 if t.hour < 17 else 2

    return sorted(items, key=lambda i: (period(i), i.sort_order))


def apply_order(current: Sequence, new: Sequence) -> None:
    """Give `new` (the same items, rearranged) consecutive sort_order values and the day's time slots."""
    slots = [(i.start_time, i.end_time) for i in current if _kind(i) not in FIXED_TIME]
    movable = [i for i in new if _kind(i) not in FIXED_TIME]
    for item, (start, end) in zip(movable, slots):
        item.start_time, item.end_time = start, end
    for position, item in enumerate(new):
        item.sort_order = position


def distance_km(a, b) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a.latitude, a.longitude, b.latitude, b.longitude))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * math.asin(min(1.0, math.sqrt(h)))


def _located(item) -> bool:
    return item.latitude is not None and item.longitude is not None


def path_km(items: Sequence) -> float:
    points = [i for i in items if _located(i)]
    return sum(distance_km(a, b) for a, b in zip(points, points[1:]))


def optimise(items: Sequence) -> list:
    """Reorder only the movable stops, among the positions they already occupy, to shorten the day's path."""
    order = list(items)
    spots = [n for n, i in enumerate(order) if _located(i) and _kind(i) not in FIXED_PLACE]
    if len(spots) < 2:
        return order
    best = path_km(order)
    improved, rounds = True, 0
    while improved and rounds < 50:            # pairwise swaps and segment reversals until nothing helps
        improved, rounds = False, rounds + 1
        for x in range(len(spots)):
            for y in range(x + 1, len(spots)):
                for candidate in (_swapped(order, spots[x], spots[y]), _reversed(order, spots[x:y + 1])):
                    length = path_km(candidate)
                    if length < best - 0.05:
                        order, best, improved = candidate, length, True
    return order


def _swapped(order: list, a: int, b: int) -> list:
    out = list(order)
    out[a], out[b] = out[b], out[a]
    return out


def _reversed(order: list, positions: list[int]) -> list:
    out = list(order)
    for target, source in zip(positions, reversed(positions)):
        out[target] = order[source]
    return out
