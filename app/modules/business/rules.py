"""Booking and money rules. Pure functions, no database."""
from __future__ import annotations

import re
from datetime import date

COMMISSION_BPS = {"stay": 500, "tours": 1200, "transport": 500, "dining": 700, "other": 1000}   # 100 = 1%
HOLDS_INVENTORY = ("awaiting_payment", "paid", "confirmed", "in_progress")

# action -> (who may do it, statuses it applies to, resulting status)
ACTIONS: dict[str, tuple[str, tuple[str, ...], str]] = {
    "accept": ("business", ("pending_availability",), "awaiting_payment"),
    "decline": ("business", ("pending_availability", "awaiting_payment"), "cancelled"),
    "confirm": ("business", ("awaiting_payment", "paid"), "confirmed"),       # money settled outside the app for now
    "start": ("business", ("confirmed",), "in_progress"),
    "complete": ("business", ("confirmed", "in_progress"), "completed"),
    "call_off": ("business", ("paid", "confirmed"), "cancelled"),            # the supplier cannot deliver: full refund
    "cancel": ("customer", ("pending_availability", "awaiting_payment", "confirmed"), "cancelled"),
}


HOLD_HOURS = 48          # an accepted request keeps its place this long while waiting for payment


def refund_on_customer_cancel(*, free_cancel_days: int | None, start: date, today: date) -> bool:
    return free_cancel_days is not None and (start - today).days >= free_cancel_days


def next_status(action: str, actor: str, current: str) -> str | None:
    rule = ACTIONS.get(action)
    if rule is None or rule[0] != actor or current not in rule[1]:
        return None
    return rule[2]


def allowed_actions(actor: str, current: str) -> list[str]:
    return [name for name, (who, froms, _) in ACTIONS.items() if who == actor and current in froms]


def nights(start: date, end: date) -> int:
    return max((end - start).days, 1)


def total_minor(*, price_minor: int, price_unit: str, start: date, end: date, guests: int, units: int) -> int:
    if price_unit == "night":
        return price_minor * units * nights(start, end)
    if price_unit == "person":
        return price_minor * guests
    return price_minor * units


def commission_minor(total: int, bps: int) -> int:
    return (total * bps + 5_000) // 10_000          # half up, whole minor units


def fits(*, quantity: int, taken: list[tuple[date, date, int]], start: date, end: date, units: int) -> bool:
    """Is there room on every single day of the stay? `taken` are (start, end-exclusive, units) already promised."""
    for offset in range(nights(start, end)):
        day = date.fromordinal(start.toordinal() + offset)
        if sum(u for s, e, u in taken if s <= day < e) + units > quantity:
            return False
    return True


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:150] or "business"
