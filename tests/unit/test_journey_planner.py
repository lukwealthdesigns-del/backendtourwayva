from datetime import date, time

from app.modules.transport.planner import Service, journeys, summarise

DAY = date(2027, 3, 1)          # a Monday


def bus(key, a, b, hour, minutes=120, price=1000, seats=10, taken=None, days=range(7), country_b="Nigeria"):
    return Service(key, a, "Nigeria", b, country_b, time(hour), minutes, tuple(days), (), price, "NGN", seats, taken or {})


def test_finds_direct_and_connecting_journeys_and_flags_risk():
    services = [bus("a", "Ibadan", "Lagos", 6), bus("b", "Lagos", "Accra", 9, 600, 5000, country_b="Ghana"),
                bus("c", "Ibadan", "Accra", 7, 900, 9000, country_b="Ghana")]
    found = journeys(services, "ibadan", "ACCRA", DAY)
    assert [[leg.service.key for leg in p] for p in found] == [["a", "b"], ["c"]]
    linked = summarise(found[0], 2)
    assert linked["tight_connection"] and linked["international"] and linked["waits"] == [60]
    assert linked["totals"] == [{"currency": "NGN", "amount_minor": 12000}]


def test_full_buses_and_impossible_connections_are_left_out():
    full = bus("a", "Ibadan", "Lagos", 6, seats=2, taken={DAY: 2})
    assert journeys([full], "Ibadan", "Lagos", DAY) == []
    monday_only = bus("b", "Lagos", "Accra", 5, days=[0])      # leaves before the first bus arrives, next run is a week away
    assert journeys([bus("a", "Ibadan", "Lagos", 6), monday_only], "Ibadan", "Accra", DAY) == []


def test_a_connection_can_be_next_morning():
    (path,) = journeys([bus("a", "Ibadan", "Lagos", 22), bus("b", "Lagos", "Accra", 6)], "Ibadan", "Accra", DAY)
    assert path[1].departs.date() == date(2027, 3, 2)
