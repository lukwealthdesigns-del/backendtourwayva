"""Aggregates every module router under a single /api/v1 router."""
from fastapi import APIRouter

from app.api.routers.activities import router as activities_router
from app.api.routers.admin import router as admin_router
from app.api.routers.two_factor import router as two_factor_router
from app.api.routers.trip_checklist import router as trip_checklist_router
from app.api.routers.trip_sections import router as trip_sections_router
from app.api.routers.explore import router as explore_router
from app.api.routers.trip_places import router as trip_places_router
from app.api.routers.trip_os import router as trip_os_router
from app.api.routers.transport import router as transport_router
from app.api.routers.guides import admin_router as guides_admin_router, router as guides_router
from app.api.routers.marketplace import admin_router as market_admin_router, router as market_router
from app.api.routers.business import admin_router as business_admin_router, bookings_router, public_router as storefront_router, router as business_router
from app.api.routers.attachments import router as attachments_router
from app.api.routers.auth import router as auth_router
from app.api.routers.collaboration import router as collaboration_router
from app.api.routers.companion import router as companion_router
from app.api.routers.currency import router as currency_router
from app.api.routers.discover import router as discover_router
from app.api.routers.entitlements import router as entitlements_router
from app.api.routers.flights import router as flights_router
from app.api.routers.guest import router as guest_router
from app.api.routers.moderation import router as moderation_router
from app.api.routers.admin_content import router as admin_content_router
from app.api.routers.telemetry import router as telemetry_router
from app.api.routers.moments import router as moments_router
from app.api.routers.i18n import admin_router as i18n_admin_router, router as i18n_router
from app.api.routers.sharing import public_router as public_sharing_router, router as sharing_router
from app.api.routers.hotels import router as hotels_router
from app.api.routers.images import router as images_router
from app.api.routers.destinations import router as destinations_router
from app.api.routers.location import router as location_router
from app.api.routers.maps import router as maps_router
from app.api.routers.memory import router as memory_router
from app.api.routers.notifications import router as notifications_router
from app.api.routers.payments import router as payments_router
from app.api.routers.planning import limits_router as planning_limits_router
from app.api.routers.planning import router as planning_router
from app.api.routers.places import router as places_router
from app.api.routers.saved_places import router as saved_places_router
from app.api.routers.rag import router as rag_router
from app.api.routers.subscriptions import router as subscriptions_router
from app.api.routers.trials import router as trials_router
from app.api.routers.trip_extras import router as trip_extras_router
from app.api.routers.trips import router as trips_router
from app.api.routers.travel_history import router as travel_history_router
from app.api.routers.uploads import router as uploads_router
from app.api.routers.users import router as users_router
from app.api.routers.weather import router as weather_router

api_v1_router = APIRouter()
api_v1_router.include_router(auth_router)
api_v1_router.include_router(guest_router)
api_v1_router.include_router(sharing_router)
api_v1_router.include_router(public_sharing_router)
api_v1_router.include_router(moderation_router)
api_v1_router.include_router(admin_content_router)
api_v1_router.include_router(telemetry_router)
api_v1_router.include_router(moments_router)
api_v1_router.include_router(i18n_router)
api_v1_router.include_router(i18n_admin_router)
api_v1_router.include_router(users_router)
api_v1_router.include_router(uploads_router)
api_v1_router.include_router(attachments_router)

# --- Phase 2: Core Travel ---
api_v1_router.include_router(location_router)
api_v1_router.include_router(destinations_router)
api_v1_router.include_router(currency_router)
api_v1_router.include_router(discover_router)
api_v1_router.include_router(weather_router)
api_v1_router.include_router(images_router)
api_v1_router.include_router(maps_router)
api_v1_router.include_router(hotels_router)
api_v1_router.include_router(flights_router)
api_v1_router.include_router(activities_router)
api_v1_router.include_router(places_router)
api_v1_router.include_router(saved_places_router)

# --- Phase 3: Planning ---
api_v1_router.include_router(trips_router)
api_v1_router.include_router(trip_extras_router)
api_v1_router.include_router(travel_history_router)

# --- Phase 4: AI (partial — see module docstrings for scope) ---
api_v1_router.include_router(memory_router)
api_v1_router.include_router(rag_router)
api_v1_router.include_router(companion_router)

# --- Phase 5: Collaboration ---
api_v1_router.include_router(collaboration_router)

# --- Phase 6: Monetization ---
api_v1_router.include_router(subscriptions_router)
api_v1_router.include_router(payments_router)
api_v1_router.include_router(planning_router)
api_v1_router.include_router(planning_limits_router)
api_v1_router.include_router(trials_router)
api_v1_router.include_router(entitlements_router)

# --- Phase 7: Admin ---
api_v1_router.include_router(admin_router)
api_v1_router.include_router(two_factor_router)
api_v1_router.include_router(trip_checklist_router)
api_v1_router.include_router(trip_sections_router)
api_v1_router.include_router(explore_router)
api_v1_router.include_router(trip_places_router)
api_v1_router.include_router(trip_os_router)
api_v1_router.include_router(transport_router)
api_v1_router.include_router(guides_router)
api_v1_router.include_router(guides_admin_router)
for _router in (business_router, storefront_router, bookings_router, business_admin_router, market_router, market_admin_router):
    api_v1_router.include_router(_router)

# --- Phase 8: Notifications, Security, Analytics ---
api_v1_router.include_router(notifications_router)

# As later phases are implemented, their routers are included here too:
#   from app.api.routers.discover import router as discover_router
#   from app.api.routers.trips import router as trips_router
#   from app.api.routers.companion import router as companion_router
#   from app.api.routers.admin import router as admin_router
#   ... etc.
