from datetime import time
from types import SimpleNamespace as NS

from app.modules.itinerary.ordering import apply_order, display_order, optimise, path_km


def stop(name, lon, start=None, kind="activity", sort=0):
    return NS(name=name, latitude=0.0, longitude=lon, start_time=start, end_time=None, item_type=kind, sort_order=sort)


def test_times_stay_in_their_slots_when_stops_swap():
    a, b = stop("a", 0, time(9), sort=0), stop("b", 1, time(14), sort=1)
    apply_order([a, b], [b, a])
    assert (b.sort_order, b.start_time, a.sort_order, a.start_time) == (0, time(9), 1, time(14))


def test_a_flight_keeps_its_time():
    flight, walk = stop("f", 0, time(8), "flight"), stop("w", 1, time(15), sort=1)
    apply_order([flight, walk], [walk, flight])
    assert flight.start_time == time(8) and walk.start_time == time(15)


def test_optimiser_untangles_a_zigzag_without_moving_the_hotel():
    hotel = stop("h", 0, kind="hotel")
    stops = [hotel, stop("far", 3, sort=1), stop("near", 1, sort=2), stop("mid", 2, sort=3)]
    best = optimise(display_order(stops))
    assert [s.name for s in best] == ["h", "near", "mid", "far"] and path_km(best) < path_km(stops)


def test_nothing_to_optimise():
    one = [stop("a", 0)]
    assert optimise(one) == one and optimise([]) == []
