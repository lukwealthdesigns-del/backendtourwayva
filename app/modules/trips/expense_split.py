"""
Who owes whom. Pure logic, no database.

Money is handled in whole hundredths so shares always add up to the amount.
Currencies are never mixed: each gets its own balances and repayments.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Iterable, Optional


def split_evenly(amount_minor: int, people: list[str]) -> dict[str, int]:
    """Equal shares; leftover hundredths go one each to the first people in a stable order."""
    ordered = sorted(people)
    share, extra = divmod(amount_minor, len(ordered))
    return {person: share + (1 if i < extra else 0) for i, person in enumerate(ordered)}


def balances(expenses: Iterable[tuple[float, str, Optional[str], Optional[list[str]]]]) -> dict[str, dict[str, int]]:
    """expenses: (amount, currency, payer, shared_by). Returns {currency: {person: net}}; positive = is owed."""
    net: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for amount, currency, payer, shared_by in expenses:
        people = list(dict.fromkeys(shared_by or []))
        if not payer or not people:
            continue
        minor = round(amount * 100)
        net[currency][payer] += minor
        for person, share in split_evenly(minor, people).items():
            net[currency][person] -= share
    return {c: {p: v for p, v in people.items() if v} for c, people in net.items()}


def settle(net: dict[str, int]) -> list[tuple[str, str, int]]:
    """A short list of (from, to, amount) repayments that clears every balance."""
    owes = sorted(((-v, p) for p, v in net.items() if v < 0), reverse=True)
    owed = sorted(((v, p) for p, v in net.items() if v > 0), reverse=True)
    result, i, j = [], 0, 0
    while i < len(owes) and j < len(owed):
        debt, debtor = owes[i]
        credit, creditor = owed[j]
        paid = min(debt, credit)
        result.append((debtor, creditor, paid))
        owes[i], owed[j] = (debt - paid, debtor), (credit - paid, creditor)
        i += owes[i][0] == 0
        j += owed[j][0] == 0
    return result
