"""
"Things to do in <destination>" by category, from Google Places. Nothing is stored: results are shown
with attribution and the traveller chooses what to add to their plan.
"""
from __future__ import annotations

from typing import Optional

from app.providers.google_maps.client import google_request
from app.providers.google_maps.parsing import PLACE_FIELDS, PLACES_BASE, parse_places
from app.providers.hotels.google_places_provider import photo_url_for

# category -> (what to search for, the itinerary item type it becomes)
CATEGORIES: dict[str, tuple[str, str]] = {
    "attractions": ("top tourist attractions", "attraction"),
    "restaurants": ("best restaurants", "restaurant"),
    "cafes": ("cafes", "restaurant"),
    "photo_spots": ("scenic photo spots", "attraction"),
    "romantic": ("romantic places", "attraction"),
    "bars": ("bars and lounges", "restaurant"),
    "shopping": ("shopping", "activity"),
    "zoos": ("zoos and aquariums", "attraction"),
    "hiking": ("hiking trails", "activity"),
    "nature": ("parks and nature", "attraction"),
    "museums": ("museums", "attraction"),
    "bakeries": ("bakeries", "restaurant"),
    "games": ("games and entertainment centres", "activity"),
    "beaches": ("beaches", "attraction"),
    "nightlife": ("nightlife", "activity"),
    "family": ("family friendly activities", "activity"),
}


async def explore(destination: str, category: str, *, language: Optional[str] = None) -> list[dict]:
    """Up to 20 places. Raises ProviderUnavailableError when Google Places is not configured or failing."""
    query, item_type = CATEGORIES[category]
    body = {"textQuery": f"{query} in {destination}", "pageSize": 20}
    if language:
        body["languageCode"] = language
    data = await google_request("google_places", "POST", f"{PLACES_BASE}/places:searchText", field_mask=PLACE_FIELDS, body=body)
    return [
        {
            "place_id": p["place_id"], "name": p["name"], "address": p.get("address"), "item_type": item_type,
            "latitude": p["latitude"], "longitude": p["longitude"], "rating": p.get("rating"),
            "rating_count": p.get("user_rating_count"), "summary": p.get("summary"), "price_level": p.get("price_level"),
            "photo_url": photo_url_for(p.get("photo_name")), "maps_url": p.get("maps_url"), "website": p.get("website"),
        }
        for p in parse_places(data)
    ]
