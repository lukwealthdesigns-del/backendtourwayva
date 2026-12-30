import asyncio
from datetime import date

import pytest
from pydantic import ValidationError

from app.modules.itinerary.schemas import TripItemCreateRequest
from app.modules.places import explore as explore_module
from app.modules.planning.domain import TripSpec
from app.modules.planning.llm_io import build_generation_messages
from app.modules.trips.schemas import TripDetails


def _messages(details):
    spec = TripSpec(destination="Lagos", start_date=date(2027, 1, 1), end_date=date(2027, 1, 3), details=details)
    return build_generation_messages(spec=spec, currency="NGN", preferences={}, memories=[], geo={}, hotels=[], activities=[], forecast=[])


def test_traveller_details_reach_the_planner():
    system, user = _messages({"children": 2, "accessibility": ["wheelchair"], "stops": ["Accra"]})
    assert "accessibility" in system["content"] and '"Accra"' in user["content"] and '"children": 2' in user["content"]


def test_no_details_changes_nothing_in_the_prompt():
    system, _ = _messages(None)
    assert "trip_details" not in system["content"]


def test_details_and_item_fields_are_validated():
    assert TripDetails(stops=[" Accra ", ""]).stops == ["Accra"]
    with pytest.raises(ValidationError):
        TripDetails(purpose="smuggling")
    with pytest.raises(ValidationError):
        TripItemCreateRequest(item_type="note", title="x", image_url="javascript:alert(1)")


def test_explore_returns_places_with_the_right_item_type(monkeypatch):
    async def fake(provider, method, url, *, field_mask, body):
        assert body["textQuery"] == "museums in Paris"
        return {"places": [{"id": "p1", "displayName": {"text": "Louvre"}, "location": {"latitude": 48.86, "longitude": 2.34}, "rating": 4.7}]}

    monkeypatch.setattr(explore_module, "google_request", fake)
    (place,) = asyncio.run(explore_module.explore("Paris", "museums"))
    assert place["name"] == "Louvre" and place["item_type"] == "attraction" and place["rating"] == 4.7
