"""
Companion tool system (Master Blueprint sections 39-40).

This is the piece that turns Companion from "a chatbot with your
notes" into something that can actually look things up. Two rules
are non-negotiable here, straight from the blueprint:

  Section 39: "Never allow the LLM to directly execute arbitrary
  database queries." -> every tool below calls an existing,
  already-validated Service (TripService, HotelService, etc.) - never
  raw SQL, never a bespoke query built from LLM-supplied text.

  Section 40: "Every tool must independently verify: user identity,
  user ownership, trip membership, permissions, feature entitlement.
  The LLM cannot bypass authorization." -> every tool function takes
  a ToolExecutionContext carrying the SERVER-VERIFIED user (from the
  JWT, via get_current_user) - never a user_id the LLM might try to
  pass as an argument. Any trip_id the LLM supplies IS treated as
  untrusted input and is re-checked via
  TripService.get_trip_authorized on every call.

Scope: lookups, PROPOSALS and one non-destructive checkpoint. The model
never edits a trip directly — propose_add/update/delete_trip_item and
propose_itinerary_revision only create a PENDING change that a human must
confirm (see change_service.py). `create_trip_version` saves the CURRENT
itinerary as a restorable checkpoint (append-only, editor access required).
Which tools a request may use is decided by its INTENT (intents.py); the agent
node refuses anything outside that allow-list, and every tool below still
re-authorizes the user itself.

Tool failures never raise past this module for the caller to crash
on - they're translated into {"error": "..."} results that get fed
back to the model, which the system prompt already instructs to be
honest about rather than paper over (see companion/service.py).
"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.modules.companion.intents import TOOL_FEATURES
from app.db.models.user import User
from app.modules.activities.service import ActivityService
from app.modules.currency.service import CurrencyService
from app.modules.flights.service import FlightService
from app.modules.geocoding.service import GeocodingService
from app.modules.hotels.service import HotelService
from app.modules.itinerary.service import ItineraryService
from app.modules.memory.service import MemoryService
from app.modules.places.service import PlaceService
from app.modules.rag.retrieval_service import RAGRetrievalService
from app.modules.trips.service import TripService
from app.modules.weather.service import WeatherService


_MAX_CARD_TRIPS = 8
_MAX_PHOTOS = 4


@dataclass(frozen=True)
class ToolExecutionContext:
    db: AsyncSession
    user: User
    conversation_id: uuid.UUID
    llm: Any = None   # injected LLMProvider for tools that call the model (revisions); None => default provider
    # Filled in by tools while a reply is produced, then stored on the assistant message as `meta`: the trips the
    # answer drew on (the app shows cards for the ones the reply mentions) and photos to display with it.
    collected: dict = field(default_factory=lambda: {"trip_ids": [], "images": [], "bookings": []})

    def note_trip(self, trip_id: Any) -> None:
        tid = str(trip_id)
        if tid not in self.collected["trip_ids"] and len(self.collected["trip_ids"]) < _MAX_CARD_TRIPS:
            self.collected["trip_ids"].append(tid)


# --- OpenAI function-calling tool schemas ---

TOOL_SCHEMAS: list[dict] = [
    {"type": "function", "function": {"name": 'search_marketplace', "description": 'Search stays, tours and services that verified businesses on TourWayva offer, with real prices. Use before suggesting anything bookable.',
        "parameters": {"type": "object", "properties": {'query': {'type': 'string'}, 'city': {'type': 'string'}, 'kind': {'type': 'string', 'enum': ['stay', 'tours', 'transport', 'dining', 'other']}, 'date': {'type': 'string', 'description': 'YYYY-MM-DD'}, 'guests': {'type': 'integer'}}, "required": []}}},
    {"type": "function", "function": {"name": 'search_journeys', "description": 'Find scheduled buses and other transport between two cities on TourWayva, including connections.',
        "parameters": {"type": "object", "properties": {'origin': {'type': 'string'}, 'destination': {'type': 'string'}, 'date': {'type': 'string', 'description': 'YYYY-MM-DD'}, 'passengers': {'type': 'integer'}}, "required": ['origin', 'destination', 'date']}}},
    {"type": "function", "function": {"name": 'prepare_booking', "description": 'Prepare a booking for the user to APPROVE. It sends nothing: the app shows a card with an approve button. Use listing_id exactly as a search returned it. Never say a booking was made.',
        "parameters": {"type": "object", "properties": {'listing_id': {'type': 'string'}, 'start_date': {'type': 'string', 'description': 'YYYY-MM-DD'}, 'end_date': {'type': 'string', 'description': 'check-out, only for nightly stays'}, 'guests': {'type': 'integer'}, 'units': {'type': 'integer'}}, "required": ['listing_id', 'start_date', 'guests']}}},
    {
        "type": "function",
        "function": {
            "name": "show_place_photos",
            "description": (
                "Show the user real photos of places. Use it when they ask to see pictures, or when a photo would "
                "clearly help (a destination, landmark, hotel area or dish). Pass 1-4 DIFFERENT, specific names, "
                "each with its city or country (e.g. 'Eiffel Tower Paris', 'Louvre Museum Paris'). The photos appear "
                "under your reply automatically."
            ),
            "parameters": {
                "type": "object",
                "properties": {"queries": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 4}},
                "required": ["queries"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_trip_history",
            "description": "Look up the user's past completed trips, optionally filtered to a destination (e.g. 'What was my last trip to France?').",
            "parameters": {
                "type": "object",
                "properties": {
                    "destination": {"type": "string", "description": "Optional destination filter"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_my_profile",
            "description": "Get the current user's own profile (name, country, currency, language).",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_my_memories",
            "description": "Get facts Tour-Wayva has remembered about the current user's travel preferences.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_trip",
            "description": "Get details of one of the current user's trips by ID.",
            "parameters": {
                "type": "object",
                "properties": {"trip_id": {"type": "string", "description": "UUID of the trip"}},
                "required": ["trip_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_trip_itinerary",
            "description": "Get the full day-by-day itinerary (all items) for one of the current user's trips.",
            "parameters": {
                "type": "object",
                "properties": {"trip_id": {"type": "string", "description": "UUID of the trip"}},
                "required": ["trip_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_hotels",
            "description": (
                "Find hotels in a destination. Results with kind=\"discovery\" are real places (name, address, rating, photo) "
                "with NO room availability or price: never state a price or availability for them. Results with kind=\"inventory\" "
                "carry a live price. Pass `destination` (free text); `city_code` is optional and only enables live prices."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "destination": {"type": "string", "description": "City or area, e.g. Paris, France"},
                    "city_code": {"type": "string", "description": "Optional 3-letter IATA city code, e.g. PAR (enables live prices)"},
                    "check_in": {"type": "string", "description": "YYYY-MM-DD"},
                    "check_out": {"type": "string", "description": "YYYY-MM-DD"},
                    "adults": {"type": "integer", "default": 1},
                },
                "required": ["destination", "check_in", "check_out"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_flight_status",
            "description": "Look up the live status of a specific flight by number (e.g. BA75): scheduled, active, landed, cancelled, delays, terminal and gate. found=false means no record: say so, never guess.",
            "parameters": {
                "type": "object",
                "properties": {
                    "flight_iata": {"type": "string", "description": "Flight number such as BA75"},
                    "flight_date": {"type": "string", "description": "Optional YYYY-MM-DD"},
                },
                "required": ["flight_iata"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_flights",
            "description": "Search live flight offers via Amadeus.",
            "parameters": {
                "type": "object",
                "properties": {
                    "origin": {"type": "string", "description": "3-letter IATA airport/city code"},
                    "destination": {"type": "string", "description": "3-letter IATA airport/city code"},
                    "departure_date": {"type": "string", "description": "YYYY-MM-DD"},
                    "return_date": {"type": "string", "description": "YYYY-MM-DD, omit for one-way"},
                    "adults": {"type": "integer", "default": 1},
                },
                "required": ["origin", "destination", "departure_date"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_activities",
            "description": "Search bookable tours/activities near a coordinate via Amadeus.",
            "parameters": {
                "type": "object",
                "properties": {
                    "latitude": {"type": "number"},
                    "longitude": {"type": "number"},
                    "radius_km": {"type": "integer", "default": 5},
                },
                "required": ["latitude", "longitude"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "Get current weather conditions at a coordinate.",
            "parameters": {
                "type": "object",
                "properties": {"latitude": {"type": "number"}, "longitude": {"type": "number"}},
                "required": ["latitude", "longitude"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "convert_currency",
            "description": "Convert an amount from one currency to another using a live exchange rate.",
            "parameters": {
                "type": "object",
                "properties": {
                    "amount": {"type": "number"},
                    "base": {"type": "string", "description": "3-letter currency code, e.g. USD"},
                    "target": {"type": "string", "description": "3-letter currency code, e.g. NGN"},
                },
                "required": ["amount", "base", "target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "geocode",
            "description": "Look up coordinates and location details for a place name or address.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "Place name or address"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_places",
            "description": "Search Tour-Wayva's saved reference places (attractions, restaurants, etc.).",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "latitude": {"type": "number"},
                    "longitude": {"type": "number"},
                    "radius_km": {"type": "number", "default": 5},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_travel_knowledge",
            "description": (
                "Search Tour-Wayva's curated travel knowledge base for general travel guidance "
                "(visa tips, packing advice, destination overviews, etc.) — use this before answering "
                "general travel questions from memory, since it may have more specific or current info."
            ),
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "What to search for"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_add_trip_item",
            "description": (
                "Propose adding a new item (activity, hotel, restaurant, etc.) to a day of the "
                "user's trip. This does NOT change the trip yet — it creates a suggestion the user "
                "must explicitly confirm before anything is added. Always tell the user you've "
                "proposed a change and that they need to confirm it."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "trip_id": {"type": "string", "description": "UUID of the trip"},
                    "day_number": {"type": "integer", "description": "1-indexed day of the trip"},
                    "item_type": {
                        "type": "string",
                        "enum": ["hotel", "flight", "activity", "restaurant", "attraction", "transport", "note", "custom"],
                    },
                    "title": {"type": "string"},
                    "location_name": {"type": "string"},
                    "start_time": {"type": "string", "description": "HH:MM:SS, optional"},
                    "end_time": {"type": "string", "description": "HH:MM:SS, optional"},
                    "estimated_cost": {"type": "number"},
                    "currency": {"type": "string", "description": "3-letter currency code"},
                },
                "required": ["trip_id", "day_number", "item_type", "title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_update_trip_item",
            "description": (
                "Propose changing an existing trip item (e.g. its time, cost, or title). Does NOT "
                "apply the change until the user confirms it."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "item_id": {"type": "string", "description": "UUID of the trip item to change"},
                    "title": {"type": "string"},
                    "start_time": {"type": "string", "description": "HH:MM:SS"},
                    "end_time": {"type": "string", "description": "HH:MM:SS"},
                    "estimated_cost": {"type": "number"},
                    "currency": {"type": "string"},
                },
                "required": ["item_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_delete_trip_item",
            "description": (
                "Propose removing an item from the user's trip. Does NOT delete it until the user "
                "confirms."
            ),
            "parameters": {
                "type": "object",
                "properties": {"item_id": {"type": "string", "description": "UUID of the trip item to remove"}},
                "required": ["item_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_itinerary_revision",
            "description": (
                "Propose a broader change to a whole trip from a plain-language request, e.g. 'make it cheaper', "
                "'remove day 3', 'reduce walking', 'make it more relaxed', 'add more museums', 'replace the hotel'. "
                "The revised plan is validated (times, travel, budget) and stored as a PROPOSAL the user must "
                "confirm; nothing changes until they do."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "trip_id": {"type": "string", "description": "UUID of the trip"},
                    "instruction": {"type": "string", "description": "The user's request, in their own words"},
                },
                "required": ["trip_id", "instruction"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_trip_version",
            "description": "Save the trip's CURRENT itinerary as a named checkpoint version the user can restore later. Changes nothing.",
            "parameters": {
                "type": "object",
                "properties": {
                    "trip_id": {"type": "string"},
                    "label": {"type": "string", "description": "Short name for the checkpoint"},
                },
                "required": ["trip_id", "label"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculate_route",
            "description": "Distance and travel time between two coordinates (use geocode first for place names).",
            "parameters": {
                "type": "object",
                "properties": {
                    "origin_latitude": {"type": "number"}, "origin_longitude": {"type": "number"},
                    "destination_latitude": {"type": "number"}, "destination_longitude": {"type": "number"},
                    "mode": {"type": "string", "enum": ["walking", "driving", "cycling", "transit"], "default": "walking"},
                },
                "required": ["origin_latitude", "origin_longitude", "destination_latitude", "destination_longitude"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_destinations",
            "description": (
                "Find destinations that fit a budget and preferences (e.g. 'I have 700,000 NGN, where can I go for "
                "7 days?'). Returns ranked destinations with estimated costs, weather and reasons."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "budget_amount": {"type": "number"},
                    "budget_currency": {"type": "string", "description": "3-letter code, e.g. NGN"},
                    "duration_days": {"type": "integer", "default": 7},
                    "travelers": {"type": "integer", "default": 1},
                    "origin": {"type": "string"},
                    "travel_style": {"type": "string"},
                    "interests": {"type": "array", "items": {"type": "string"}},
                    "climate_preference": {"type": "string"},
                    "max_results": {"type": "integer", "default": 3},
                },
                "required": ["budget_amount", "budget_currency"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_traveler_moments",
            "description": "Find real posts (Moments) other travellers shared about a destination or place, to show what a place is actually like. "
                           "Returns short captions, places and like counts with a link to each; quote them as other travellers' experiences, never as facts.",
            "parameters": {"type": "object", "properties": {"destination": {"type": "string", "description": "City, place or topic, e.g. 'Zanzibar' or 'street food'"},
                                                            "limit": {"type": "integer", "description": "1 to 5 (default 4)"}}, "required": ["destination"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_saved_places",
            "description": "List the user's saved (bookmarked) places, optionally filtered to one trip.",
            "parameters": {
                "type": "object",
                "properties": {"trip_id": {"type": "string", "description": "Optional UUID of a trip to filter by"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_place",
            "description": "Bookmark a place (destination, hotel, activity) for the user to find later. Idempotent.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "category": {"type": "string", "enum": ["attraction", "restaurant", "landmark", "museum", "park",
                                                            "shopping", "nightlife", "other"]},
                    "latitude": {"type": "number"}, "longitude": {"type": "number"},
                    "city": {"type": "string"}, "country": {"type": "string", "description": "2-letter ISO code"},
                    "notes": {"type": "string"}, "trip_id": {"type": "string", "description": "Optional trip UUID"},
                },
                "required": ["name", "latitude", "longitude"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "replace_hotel",
            "description": (
                "Swap a trip's hotel for a SPECIFIC hotel found via search_hotels (use its hotel_id). "
                "Fetches a fresh price and recalculates cost immediately — no confirmation needed, unlike "
                "propose_itinerary_revision, since this is picking a concrete search result, not an open-ended change."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "trip_id": {"type": "string"},
                    "item_id": {"type": "string", "description": "The existing hotel trip item's id (from get_trip_itinerary)"},
                    "new_hotel_id": {"type": "string", "description": "hotel_id from a search_hotels result"},
                },
                "required": ["trip_id", "item_id", "new_hotel_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_flight_to_trip",
            "description": (
                "Add a SPECIFIC flight offer (from search_flights) to a trip day as a verified item. "
                "Pass the offer's fields exactly as search_flights returned them."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "trip_id": {"type": "string"},
                    "day_id": {"type": "string", "description": "Which trip day this flight departs on"},
                    "offer_id": {"type": "string"}, "origin": {"type": "string"}, "destination": {"type": "string"},
                    "departure_time": {"type": "string", "description": "ISO 8601"},
                    "arrival_time": {"type": "string", "description": "ISO 8601"},
                    "duration_iso8601": {"type": "string"}, "stops": {"type": "integer"},
                    "airline_codes": {"type": "array", "items": {"type": "string"}},
                    "price_total": {"type": "number"}, "currency": {"type": "string"}, "provider": {"type": "string"},
                    "cabin": {"type": "string"},
                },
                "required": ["trip_id", "day_id", "offer_id", "origin", "destination", "departure_time",
                            "arrival_time", "duration_iso8601", "stops", "airline_codes", "price_total",
                            "currency", "provider"],
            },
        },
    },
]


def _parse_uuid(value: Any, field_name: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError) as exc:
        raise AppError(f"'{field_name}' is not a valid ID.") from exc


def _parse_date(value: Optional[str], field_name: str) -> Optional[date]:
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise AppError(f"'{field_name}' must be in YYYY-MM-DD format.") from exc


async def _get_my_profile(args: dict, ctx: ToolExecutionContext) -> dict:
    u = ctx.user
    return {
        "first_name": u.first_name,
        "last_name": u.last_name,
        "username": u.username,
        "country": u.country,
        "currency": u.currency,
        "language": u.language,
        "timezone": u.timezone,
    }


async def _get_my_memories(args: dict, ctx: ToolExecutionContext) -> dict:
    memories = await MemoryService(ctx.db).list_enabled_for_user(ctx.user.id)
    return {"memories": [m.content for m in memories]}


async def _get_trip(args: dict, ctx: ToolExecutionContext) -> dict:
    trip_id = _parse_uuid(args.get("trip_id"), "trip_id")
    # Re-verified here regardless of what the model claims - this is
    # the section-40 checkpoint. ctx.user.id comes from the JWT, never the LLM.
    trip = await TripService(ctx.db).get_trip_authorized(trip_id=trip_id, user_id=ctx.user.id)
    ctx.note_trip(trip.id)
    return {
        "title": trip.title,
        "destination": trip.destination,
        "origin": trip.origin,
        "start_date": trip.start_date.isoformat(),
        "end_date": trip.end_date.isoformat(),
        "travelers": trip.travelers,
        "budget_amount": trip.budget_amount,
        "budget_currency": trip.budget_currency,
        "status": trip.status.value,
    }


async def _get_trip_itinerary(args: dict, ctx: ToolExecutionContext) -> dict:
    trip_id = _parse_uuid(args.get("trip_id"), "trip_id")
    await TripService(ctx.db).get_trip_authorized(trip_id=trip_id, user_id=ctx.user.id)
    ctx.note_trip(trip_id)
    days = await ItineraryService(ctx.db).get_full_itinerary(trip_id)
    return {
        "days": [
            {
                "day_number": d.day_number,
                "date": d.date.isoformat(),
                "items": [
                    {
                        "title": i.title,
                        "type": i.item_type.value,
                        "location": i.location_name,
                        "start_time": i.start_time.isoformat() if i.start_time else None,
                        "end_time": i.end_time.isoformat() if i.end_time else None,
                        "estimated_cost": i.estimated_cost,
                        "currency": i.currency,
                    }
                    for i in getattr(d, "items", [])
                ],
            }
            for d in days
        ]
    }


async def _search_hotels(args: dict, ctx: ToolExecutionContext) -> dict:
    check_in = _parse_date(args.get("check_in"), "check_in")
    check_out = _parse_date(args.get("check_out"), "check_out")
    if check_in is None or check_out is None:
        raise AppError("check_in and check_out are required.")

    service = HotelService()
    city_code = str(args.get("city_code", "") or "").strip()
    if len(city_code) == 3 and service.inventory_available():
        result = await service.search(city_code=city_code, check_in=check_in, check_out=check_out, adults=int(args.get("adults", 1)))
        return result.model_dump(mode="json")

    destination = str(args.get("destination", "") or "").strip()
    if not destination:
        raise AppError("A destination is required.")
    from app.modules.geocoding.service import GeocodingService

    place = await GeocodingService().forward_geocode(destination)
    result = await service.discover(
        destination=destination, latitude=place.latitude, longitude=place.longitude, check_in=check_in, check_out=check_out,
    )
    return result.model_dump(mode="json")


async def _get_flight_status(args: dict, ctx: ToolExecutionContext) -> dict:
    from app.modules.flight_status.service import FlightStatusService

    result = await FlightStatusService().get(flight_iata=str(args.get("flight_iata", "")), flight_date=args.get("flight_date") or None)
    return result.model_dump(mode="json")


async def _search_flights(args: dict, ctx: ToolExecutionContext) -> dict:
    departure_date = _parse_date(args.get("departure_date"), "departure_date")
    if departure_date is None:
        raise AppError("departure_date is required.")
    return_date = _parse_date(args.get("return_date"), "return_date")

    result = await FlightService().search(
        origin=str(args.get("origin", "")),
        destination=str(args.get("destination", "")),
        departure_date=departure_date,
        return_date=return_date,
        adults=int(args.get("adults", 1)),
    )
    return result.model_dump(mode="json")


async def _search_activities(args: dict, ctx: ToolExecutionContext) -> dict:
    if "latitude" not in args or "longitude" not in args:
        raise AppError("latitude and longitude are required.")
    result = await ActivityService().search(
        latitude=float(args["latitude"]), longitude=float(args["longitude"]),
        radius_km=int(args.get("radius_km", 5)),
    )
    return result.model_dump(mode="json")


async def _get_weather(args: dict, ctx: ToolExecutionContext) -> dict:
    if "latitude" not in args or "longitude" not in args:
        raise AppError("latitude and longitude are required.")
    result = await WeatherService().get_current(latitude=float(args["latitude"]), longitude=float(args["longitude"]))
    return result.model_dump(mode="json")


async def _convert_currency(args: dict, ctx: ToolExecutionContext) -> dict:
    for field_name in ("amount", "base", "target"):
        if field_name not in args:
            raise AppError(f"'{field_name}' is required.")
    result = await CurrencyService().convert(
        amount=float(args["amount"]), base=str(args["base"]), target=str(args["target"])
    )
    return result.model_dump(mode="json")


async def _geocode(args: dict, ctx: ToolExecutionContext) -> dict:
    query = args.get("query")
    if not query:
        raise AppError("'query' is required.")
    result = await GeocodingService().forward_geocode(str(query), precise=True)   # may be a named venue
    return result.model_dump(mode="json")


async def _search_places(args: dict, ctx: ToolExecutionContext) -> dict:
    result = await PlaceService(ctx.db).search(
        query=args.get("query"),
        category=args.get("category"),
        latitude=args.get("latitude"),
        longitude=args.get("longitude"),
        radius_km=args.get("radius_km"),
    )
    return result.model_dump(mode="json")


async def _search_travel_knowledge(args: dict, ctx: ToolExecutionContext) -> dict:
    query = args.get("query")
    if not query:
        raise AppError("'query' is required.")
    # Shared knowledge base only (Blueprint §34) — no user-private
    # data is ever retrievable through this tool.
    result = await RAGRetrievalService(ctx.db).search(str(query), top_k=3)
    if not result.results:
        return {"results": [], "note": "No matching knowledge base entries found."}
    return result.model_dump(mode="json")


async def _propose_add_trip_item(args: dict, ctx: ToolExecutionContext) -> dict:
    # Local import avoids a module-level circular import between
    # companion.tools and companion.change_service.
    from app.modules.companion.change_service import PendingChangeService

    trip_id = _parse_uuid(args.get("trip_id"), "trip_id")
    day_number = args.get("day_number")
    title = args.get("title")
    if day_number is None or not title:
        raise AppError("day_number and title are required.")

    item_fields = {
        "item_type": args.get("item_type", "custom"),
        "title": title,
        "location_name": args.get("location_name"),
        "start_time": args.get("start_time"),
        "end_time": args.get("end_time"),
        "estimated_cost": args.get("estimated_cost"),
        "currency": args.get("currency"),
    }
    change = await PendingChangeService(ctx.db).propose_add_item(
        conversation_id=ctx.conversation_id, trip_id=trip_id, proposer_id=ctx.user.id,
        day_number=int(day_number), item_fields=item_fields,
    )
    return {
        "change_id": str(change.id), "status": "pending_confirmation", "summary": change.summary,
        "note": "This is a proposal only. Tell the user to confirm or reject it before it takes effect.",
    }


async def _propose_update_trip_item(args: dict, ctx: ToolExecutionContext) -> dict:
    from app.modules.companion.change_service import PendingChangeService

    item_id = _parse_uuid(args.get("item_id"), "item_id")
    item_fields = {
        k: v
        for k, v in args.items()
        if k != "item_id" and v is not None
    }
    if not item_fields:
        raise AppError("At least one field to update is required.")

    change = await PendingChangeService(ctx.db).propose_update_item(
        conversation_id=ctx.conversation_id, item_id=item_id, proposer_id=ctx.user.id, item_fields=item_fields,
    )
    return {
        "change_id": str(change.id), "status": "pending_confirmation", "summary": change.summary,
        "note": "This is a proposal only. Tell the user to confirm or reject it before it takes effect.",
    }


async def _propose_delete_trip_item(args: dict, ctx: ToolExecutionContext) -> dict:
    from app.modules.companion.change_service import PendingChangeService

    item_id = _parse_uuid(args.get("item_id"), "item_id")
    change = await PendingChangeService(ctx.db).propose_delete_item(
        conversation_id=ctx.conversation_id, item_id=item_id, proposer_id=ctx.user.id,
    )
    return {
        "change_id": str(change.id), "status": "pending_confirmation", "summary": change.summary,
        "note": "This is a proposal only. Tell the user to confirm or reject it before it takes effect.",
    }


async def _get_trip_history(args: dict, ctx: ToolExecutionContext) -> dict:
    from app.modules.travel_history.service import TravelHistoryService

    service = TravelHistoryService(ctx.db)
    destination = args.get("destination")

    if destination:
        try:
            result = await service.find_last_trip_to(user_id=ctx.user.id, destination_query=str(destination))
            if getattr(result, "trip_id", None):
                ctx.note_trip(result.trip_id)
            return {
                "destination": result.destination,
                "start_date": result.start_date.isoformat(),
                "end_date": result.end_date.isoformat(),
            }
        except AppError as exc:
            return {"error": exc.message}

    history = await service.get_my_history(ctx.user.id)
    for d in history:
        if getattr(d, "trip_id", None):
            ctx.note_trip(d.trip_id)
    return {
        "trips": [
            {"destination": d.destination, "start_date": d.start_date.isoformat(), "end_date": d.end_date.isoformat()}
            for d in history
        ]
    }


async def _propose_itinerary_revision(args: dict, ctx: ToolExecutionContext) -> dict:
    from app.modules.planning.revision_service import RevisionService

    trip_id = _parse_uuid(args.get("trip_id"), "trip_id")
    result = await RevisionService(ctx.db, llm=ctx.llm).propose(
        conversation_id=ctx.conversation_id, trip_id=trip_id, user=ctx.user, instruction=args.get("instruction"),
    )
    if not result.get("changed"):
        return {"status": "no_change", "message": result.get("message")}
    return {
        "change_id": result["change_id"], "status": "pending_confirmation", "summary": result["summary"],
        "estimated_cost_before": result["estimated_cost_before"], "estimated_cost_after": result["estimated_cost_after"],
        "currency": result["currency"], "warnings": result["warnings"],
        "note": "This is a proposal only. Tell the user what it changes and that they must confirm or reject it "
                "before anything takes effect.",
    }


async def _create_trip_version(args: dict, ctx: ToolExecutionContext) -> dict:
    trip_id = _parse_uuid(args.get("trip_id"), "trip_id")
    label = str(args.get("label") or "").strip()
    if not label:
        raise AppError("'label' is required.")
    await TripService(ctx.db).get_trip_authorized(trip_id=trip_id, user_id=ctx.user.id, require_editor=True)
    version = await ItineraryService(ctx.db).create_checkpoint(trip_id=trip_id, actor_id=ctx.user.id, label=label)
    return {"version_number": version.version_number, "summary": version.change_summary}


async def _calculate_route(args: dict, ctx: ToolExecutionContext) -> dict:
    from app.modules.maps.service import MapsService
    from app.providers.maps.interface import TravelMode

    try:
        coords = {k: float(args[k]) for k in (
            "origin_latitude", "origin_longitude", "destination_latitude", "destination_longitude")}
        mode = TravelMode(str(args.get("mode") or "walking").lower())
    except (KeyError, TypeError, ValueError) as exc:
        raise AppError("Four coordinates and a valid travel mode are required.") from exc
    for key, value in coords.items():
        limit = 90 if key.endswith("latitude") else 180
        if not -limit <= value <= limit:
            raise AppError(f"'{key}' is out of range.")
    result = await MapsService().get_route(
        origin_lat=coords["origin_latitude"], origin_lon=coords["origin_longitude"],
        destination_lat=coords["destination_latitude"], destination_lon=coords["destination_longitude"], mode=mode,
    )
    return result.model_dump(mode="json")


async def _search_destinations(args: dict, ctx: ToolExecutionContext) -> dict:
    from pydantic import ValidationError

    from app.modules.discover.schemas import DiscoverSearchRequest
    from app.modules.discover.service import DiscoverService

    allowed = ("budget_amount", "budget_currency", "duration_days", "travelers", "origin", "travel_style",
               "interests", "climate_preference", "max_results")
    fields = {k: v for k, v in args.items() if k in allowed and v not in (None, "")}
    fields.setdefault("max_results", 3)
    try:
        payload = DiscoverSearchRequest(**fields)
    except ValidationError as exc:
        raise AppError("Invalid destination search: " + "; ".join(e["msg"] for e in exc.errors())) from exc
    response = await DiscoverService(ctx.db, llm=ctx.llm).search(user_id=ctx.user.id, payload=payload)
    return response.model_dump(mode="json")


async def _get_saved_places(args: dict, ctx: ToolExecutionContext) -> dict:
    from app.modules.saved_places.service import SavedPlaceService

    trip_id = _parse_uuid(args["trip_id"], "trip_id") if args.get("trip_id") else None
    places = await SavedPlaceService(ctx.db).list_for_user(ctx.user.id, trip_id=trip_id)
    return {"count": len(places), "places": [
        {"id": str(p.id), "name": p.name, "category": p.category.value, "city": p.city, "country": p.country,
         "latitude": p.latitude, "longitude": p.longitude, "notes": p.notes} for p in places
    ]}


async def _find_traveler_moments(args: dict, ctx: ToolExecutionContext) -> dict:
    from sqlalchemy import or_, select

    from app.db.models.moment import Moment
    from app.db.models.user import User as _User

    term = " ".join(str(args.get("destination") or "").split())[:60]
    if len(term) < 2:
        return {"error": "Tell me which place or topic to look for."}
    try:
        limit = max(1, min(int(args.get("limit") or 4), 5))
    except (TypeError, ValueError):
        limit = 4
    like = "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = (await ctx.db.execute(
        select(Moment, _User.username).join(_User, _User.id == Moment.author_id).where(
            Moment.status == "published", Moment.visibility == "public", Moment.sensitivity == "none",     # public and safe posts only
            or_(Moment.destination.ilike(like, escape="\\"), Moment.place_name.ilike(like, escape="\\"), Moment.caption.ilike(like, escape="\\"),
                Moment.hashtags.any(term.lower().lstrip("#"))))
        .order_by(Moment.like_count.desc(), Moment.published_at.desc()).limit(limit))).all()
    return {"count": len(rows), "moments": [
        {"link": f"/app/moments/{m.id}", "by": f"@{u}", "place": m.place_name or m.destination, "caption": (m.caption or "")[:280],
         "likes": m.like_count, "comments": m.comment_count} for m, u in rows]}


async def _save_place(args: dict, ctx: ToolExecutionContext) -> dict:
    from app.core.constants import PlaceCategory
    from app.modules.saved_places.schemas import SavePlaceRequest
    from app.modules.saved_places.service import SavedPlaceService

    try:
        payload = SavePlaceRequest(
            name=args["name"], category=PlaceCategory(args.get("category", "other")),
            latitude=float(args["latitude"]), longitude=float(args["longitude"]),
            city=args.get("city"), country=args.get("country"), notes=args.get("notes"), source="companion",
            trip_id=_parse_uuid(args["trip_id"], "trip_id") if args.get("trip_id") else None,
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise AppError("Invalid place details.") from exc
    result = await SavedPlaceService(ctx.db).save(user_id=ctx.user.id, payload=payload)
    return {"id": str(result.place.id), "name": result.place.name, "was_new": result.was_new}


async def _replace_hotel(args: dict, ctx: ToolExecutionContext) -> dict:
    from app.modules.itinerary.hotel_replacement_service import HotelReplacementService

    trip_id = _parse_uuid(args.get("trip_id"), "trip_id")
    item_id = _parse_uuid(args.get("item_id"), "item_id")
    new_hotel_id = str(args.get("new_hotel_id") or "").strip()
    if not new_hotel_id:
        raise AppError("'new_hotel_id' is required.")
    result = await HotelReplacementService(ctx.db).replace(
        trip_id=trip_id, item_id=item_id, new_hotel_id=new_hotel_id, user_id=ctx.user.id
    )
    return {
        "item_id": str(result.item_id), "title": result.title, "previous_cost": result.previous_cost,
        "new_cost": result.new_cost, "currency": result.currency, "cost_delta": result.cost_delta,
        "version_number": result.version_number,
    }


async def _add_flight_to_trip(args: dict, ctx: ToolExecutionContext) -> dict:
    from app.modules.itinerary.flight_booking import FlightOffer
    from app.modules.itinerary.flight_booking_service import FlightBookingService

    trip_id = _parse_uuid(args.get("trip_id"), "trip_id")
    day_id = _parse_uuid(args.get("day_id"), "day_id")
    try:
        offer = FlightOffer(
            offer_id=str(args["offer_id"]), origin=str(args["origin"]).upper(), destination=str(args["destination"]).upper(),
            departure_time=str(args["departure_time"]), arrival_time=str(args["arrival_time"]),
            duration_iso8601=str(args["duration_iso8601"]), stops=int(args["stops"]),
            airline_codes=[str(a) for a in args["airline_codes"]], price_total=float(args["price_total"]),
            currency=str(args["currency"]).upper(), provider=str(args["provider"]), cabin=args.get("cabin"),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise AppError("Invalid flight offer details.") from exc
    result = await FlightBookingService(ctx.db).add_to_trip(trip_id=trip_id, day_id=day_id, offer=offer, user_id=ctx.user.id)
    return {"item_id": str(result.item_id), "title": result.title, "estimated_cost": result.estimated_cost,
           "currency": result.currency, "version_number": result.version_number,
           "price_verified": result.price_verified, "verification_note": result.verification_note}


async def _show_place_photos(args: dict, ctx: ToolExecutionContext) -> dict:
    """Attach up to 4 photos (one per distinct place/topic) to the reply. Photos come from the image provider through
    the same cached ImageService as the rest of the app, never from the model, so nothing is invented."""
    from app.modules.images.service import ImageService

    raw = args.get("queries") or ([args["query"]] if args.get("query") else [])
    queries = [q.strip() for q in raw if isinstance(q, str) and 2 <= len(q.strip()) <= 120][:_MAX_PHOTOS]
    if not queries:
        return {"error": "Provide 1-4 place names or topics in 'queries'."}
    service = ImageService()
    shown, missing = [], []
    for q in queries:
        if len(ctx.collected["images"]) >= _MAX_PHOTOS:
            break
        try:
            img = await service.get_or_search(q)
        except Exception:  # noqa: BLE001 - a missing photo must never fail the answer
            missing.append(q)
            continue
        if any(i["url"] == img.url for i in ctx.collected["images"]):
            continue
        ctx.collected["images"].append({
            "url": img.url, "thumbnail_url": img.thumbnail_url, "alt": q,
            "photographer_name": img.photographer_name, "photographer_profile_url": img.photographer_profile_url,
            "attribution_required": img.attribution_required, "provider": img.provider, "match": getattr(img, "match", "exact"),
        })
        shown.append(q)
    return {
        "attached": shown, "unavailable": missing,
        "note": "These photos are shown to the user automatically under your reply. Do not paste links or describe them as attachments you cannot see.",
    }


async def _search_marketplace(args: dict, ctx: ToolExecutionContext) -> dict:
    from app.api.routers.marketplace import search

    kind = args.get("kind") if args.get("kind") in ("stay", "tours", "transport", "dining", "other") else None
    found = await search(q=str(args.get("query") or "")[:120] or None, city=str(args.get("city") or "")[:120] or None, kind=kind,
                         max_price=None, on=_parse_date(args.get("date"), "date"), guests=max(1, min(int(args.get("guests") or 1), 500)),
                         sort="rating", db=ctx.db)
    return {"results": [{**r, "listing_id": str(r["listing_id"]), "price": r["price_minor"] / 100} for r in found["results"][:10]]}


async def _search_journeys(args: dict, ctx: ToolExecutionContext) -> dict:
    from app.api.routers.transport import search_journeys

    day = _parse_date(args.get("date"), "date")
    if day is None:
        raise AppError("date is required.")
    found = await search_journeys(origin=str(args.get("origin", "")), destination=str(args.get("destination", "")), on=day,
                                  passengers=max(1, min(int(args.get("passengers") or 1), 50)), sort="earliest", db=ctx.db)
    return json.loads(json.dumps({"journeys": found["journeys"][:6]}, default=str))


async def _prepare_booking(args: dict, ctx: ToolExecutionContext) -> dict:
    from app.modules.business.schemas import BookingRequest
    from app.modules.business.service import BusinessService

    try:
        request = BookingRequest(listing_id=_parse_uuid(args.get("listing_id"), "listing_id"), start_date=_parse_date(args.get("start_date"), "start_date"),
                                 end_date=_parse_date(args.get("end_date"), "end_date"), guests=int(args.get("guests") or 1),
                                 units=int(args.get("units") or 0) or 1)
    except (TypeError, ValueError) as exc:
        raise AppError("Those booking details are not complete or valid.") from exc
    listing, business, departure, start, end, total = await BusinessService(ctx.db).quote(request)
    card = {"listing_id": str(listing.id), "title": listing.title, "business": business.name, "slug": business.slug,
            "start_date": start.isoformat(), "end_date": end.isoformat() if listing.price_unit == "night" else None,
            "guests": request.guests, "units": request.units, "total_minor": total, "currency": listing.currency}
    if len(ctx.collected["bookings"]) < 4:
        ctx.collected["bookings"].append(card)
    return {"prepared": card, "note": "Nothing has been sent. The user sees a card and must approve it. Do not say it is booked."}


_HANDLERS = {
    "search_marketplace": _search_marketplace,
    "search_journeys": _search_journeys,
    "prepare_booking": _prepare_booking,
    "show_place_photos": _show_place_photos,
    "get_trip_history": _get_trip_history,
    "get_my_profile": _get_my_profile,
    "get_my_memories": _get_my_memories,
    "get_trip": _get_trip,
    "get_trip_itinerary": _get_trip_itinerary,
    "search_hotels": _search_hotels,
    "search_flights": _search_flights,
    "get_flight_status": _get_flight_status,
    "search_activities": _search_activities,
    "get_weather": _get_weather,
    "convert_currency": _convert_currency,
    "geocode": _geocode,
    "search_places": _search_places,
    "search_travel_knowledge": _search_travel_knowledge,
    "propose_add_trip_item": _propose_add_trip_item,
    "propose_update_trip_item": _propose_update_trip_item,
    "propose_delete_trip_item": _propose_delete_trip_item,
    "propose_itinerary_revision": _propose_itinerary_revision,
    "create_trip_version": _create_trip_version,
    "calculate_route": _calculate_route,
    "search_destinations": _search_destinations,
    "get_saved_places": _get_saved_places,
    "find_traveler_moments": _find_traveler_moments,
    "save_place": _save_place,
    "replace_hotel": _replace_hotel,
    "add_flight_to_trip": _add_flight_to_trip,
}


async def execute_tool(name: str, arguments: dict[str, Any], ctx: ToolExecutionContext) -> dict:
    handler = _HANDLERS.get(name)
    if handler is None:
        return {"error": f"Unknown tool '{name}'."}
    try:
        feature = TOOL_FEATURES.get(name)
        if feature is not None:
            # Authoritative check, independent of what the agent chose to offer: the tool
            # respects the user's plan exactly like the equivalent REST endpoint does.
            from app.modules.entitlements.service import EntitlementService

            await EntitlementService(ctx.db).require(ctx.user.id, feature)
        return await handler(arguments, ctx)
    except AppError as exc:
        # Controlled failure (not found, forbidden, provider down, bad
        # input) -> tell the model plainly rather than crashing the
        # whole Companion turn over one failed lookup.
        return {"error": exc.message}
