from app.modules.companion.intents import INTENT_TOOLS, Intent
from app.modules.companion.tools import TOOL_SCHEMAS
from app.modules.memory.sensitivity import is_sensitive


def test_booking_tools_are_declared_and_offered():
    names = {t["function"]["name"] for t in TOOL_SCHEMAS}
    assert {"search_marketplace", "search_journeys", "prepare_booking"} <= names
    for intent in (Intent.HOTEL_SEARCH, Intent.ACTIVITY_SEARCH, Intent.DISCOVERY, Intent.GENERAL_TRAVEL, Intent.ITINERARY_EDIT):
        assert "prepare_booking" in INTENT_TOOLS[intent]


def test_sensitive_details_are_not_learned_but_travel_needs_are():
    assert is_sensitive("User was diagnosed with diabetes") and is_sensitive("User is a devout Muslim")
    for fine in ("Prefers vegetarian food", "Needs step-free access", "Likes boutique hotels", "Prefers window seats"):
        assert not is_sensitive(fine), fine
