from datetime import date

from app.modules.business import rules

D = date(2027, 3, 1)


def test_totals_and_commission():
    assert rules.total_minor(price_minor=50_000_00, price_unit="night", start=D, end=date(2027, 3, 4), guests=2, units=2) == 300_000_00
    assert rules.total_minor(price_minor=1000, price_unit="person", start=D, end=date(2027, 3, 2), guests=3, units=1) == 3000
    assert rules.commission_minor(100_000_00, 500) == 5_000_00
    assert rules.commission_minor(999, 500) == 50


def test_every_day_of_a_stay_needs_room():
    taken = [(date(2027, 3, 2), date(2027, 3, 3), 1)]
    assert not rules.fits(quantity=1, taken=taken, start=D, end=date(2027, 3, 4), units=1)
    assert rules.fits(quantity=2, taken=taken, start=D, end=date(2027, 3, 4), units=1)
    assert rules.fits(quantity=1, taken=taken, start=date(2027, 3, 3), end=date(2027, 3, 5), units=1)   # check-out day is free


def test_only_the_right_side_can_move_a_booking():
    assert rules.next_status("accept", "business", "pending_availability") == "awaiting_payment"
    assert rules.next_status("accept", "customer", "pending_availability") is None
    assert rules.next_status("complete", "business", "pending_availability") is None
    assert rules.allowed_actions("customer", "completed") == []
    assert rules.slugify("Lagos Beach Hotel & Spa!") == "lagos-beach-hotel-spa"
