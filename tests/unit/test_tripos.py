import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import pytest

from app.core.exceptions import ValidationAppError
from app.modules.notifications.quiet import is_quiet
from app.modules.trips import alerts, booking_import


def test_quiet_hours_cross_midnight_in_the_persons_zone():
    at = lambda h: datetime(2027, 1, 1, h, tzinfo=timezone.utc)
    assert is_quiet(22, 7, "Africa/Lagos", at(21))          # 22:00 in Lagos
    assert not is_quiet(22, 7, "Africa/Lagos", at(8))
    assert not is_quiet(None, None, "UTC", at(23))
    assert is_quiet(22, 7, "Not/AZone", at(23))


def test_flight_numbers_and_alerts():
    assert alerts.flight_number("Flight BA 75 to London") == "BA75"
    assert alerts.flight_number("Morning walk", None) is None
    base = {"flight_iata": "BA75", "flight_date": "2027-01-02", "status": "scheduled", "departure": {"delay_minutes": 10}}
    assert alerts.flight_alert(base) is None
    assert "delayed" in alerts.flight_alert({**base, "departure": {"delay_minutes": 95}})[1]
    assert "cancelled" in alerts.flight_alert({**base, "status": "cancelled"})[1]
    assert alerts.weather_alert(NS(date="2027-01-02", condition="Sunny")) is None
    assert alerts.weather_alert(NS(date="2027-01-02", condition="Heavy rain"))


def test_calendar_files_are_read_without_ai():
    ics = "BEGIN:VCALENDAR\nBEGIN:VEVENT\nSUMMARY:Flight BA75 Lagos\nDTSTART:20270103T2215\nLOCATION:LOS\nEND:VEVENT\nEND:VCALENDAR"
    (found,) = asyncio.run(booking_import.propose(ics))
    assert (found["item_type"], found["date"], found["start_time"]) == ("flight", "2027-01-03", "22:15")
    with pytest.raises(ValidationAppError):
        asyncio.run(booking_import.propose("BEGIN:VCALENDAR\nEND:VCALENDAR"))
