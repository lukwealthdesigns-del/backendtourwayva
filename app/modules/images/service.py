"""
ImageService — implements Blueprint §31-32: before requesting a new
image from Unsplash, normalize the search key (destination + entity
+ locale) and check the cache; only call the provider on a miss.

This is deliberately separate from the Cloudinary storage provider
(app/providers/storage/cloudinary_provider.py), which handles
*user-controlled* uploads (avatars, and eventually admin-curated
destination images). ImageService is for *discovering* stock imagery
from Unsplash to illustrate destinations/attractions/activities —
the two are complementary, not overlapping.
"""
from __future__ import annotations

from typing import Optional

from app.core.exceptions import NotFoundError
from app.modules.images.schemas import ImageResponse
from app.core.country_data import get_country
from app.core.logging import get_logger
from app.modules.images.query import core_place, geographic_candidates, image_fallback_candidates, image_query_candidates
from app.providers.images.unsplash_provider import UnsplashProvider
from app.services.cache_service import TTL_IMAGE_MISS_SECONDS, TTL_IMAGE_SECONDS, CacheService, image_cache_key

_provider = UnsplashProvider()
logger = get_logger(__name__)


class ImageService:
    @staticmethod
    def _response(result, match: str) -> ImageResponse:
        return ImageResponse(
            url=result.url, thumbnail_url=result.thumbnail_url, width=result.width, height=result.height,
            photographer_name=result.photographer_name, photographer_profile_url=result.photographer_profile_url,
            attribution_required=result.attribution_required, source="live", provider=result.provider, match=match,
        )

    @staticmethod
    async def _search(query: str, locale: str):
        return await _provider.search(f"{query} {locale}" if locale != "en" else query)

    async def _run_candidates(self, candidates: list[tuple[str, str]], locale: str) -> Optional[ImageResponse]:
        """Try (search text, match level) pairs in order and return the first photo. Each query is cached on its own (hits AND misses), so ten
        venues in the same neighbourhood share one lookup (the image provider has an hourly quota)."""
        for query, match in candidates:
            key = image_cache_key(f"~{query}", locale)
            cached = await CacheService.get_json(key)
            if cached is not None:
                if cached.get("miss"):
                    continue
                return ImageResponse(**{**cached, "source": "cache", "match": match})
            result = await self._search(query, locale)
            if result is None:
                await CacheService.set_json(key, {"miss": True}, TTL_IMAGE_MISS_SECONDS)
                continue
            response = self._response(result, match)
            await CacheService.set_json(key, response.model_dump(), TTL_IMAGE_SECONDS)
            return response
        return None

    async def _fallback(self, entity: str, locale: str) -> Optional[ImageResponse]:
        """A clearly-labelled stand-in when the exact place has no photo: this KIND of place in the area, or the area itself."""
        return await self._run_candidates(image_fallback_candidates(entity), locale)

    @staticmethod
    async def _where_is(entity: str) -> tuple[Optional[str], Optional[str]]:
        """(region, country name) for the place in a query, from the geocoder. Best effort: (None, None) when it cannot say."""
        core = core_place(entity)
        if not core:
            return None, None
        try:
            from app.modules.geocoding.service import GeocodingService

            geo = await GeocodingService().forward_geocode(core)
        except Exception:  # noqa: BLE001 - no geocoder configured / unknown place: the ladder just skips the geographic steps
            logger.info("image_geo_lookup_failed", entity=entity)
            return None, None
        info = get_country(geo.country or "")
        return (geo.region or None), (info.name if info else None)

    async def _geographic(self, entity: str, locale: str) -> Optional[ImageResponse]:
        """Wider and wider, so there is always a picture: place + country, the surrounding area, the country, then a generic travel photo."""
        region, country = await self._where_is(entity)
        return await self._run_candidates(geographic_candidates(entity, region=region, country=country), locale)

    async def get_or_search(self, entity: str, locale: str = "en") -> ImageResponse:
        cache_key = image_cache_key(entity, locale)

        cached = await CacheService.get_json(cache_key)
        if cached is not None:
            if cached.get("miss"):
                raise NotFoundError(f"No image found for '{entity}'.")      # a remembered miss: no provider call
            return ImageResponse(**{**cached, "source": "cache"})

        for query in image_query_candidates(entity) or [entity]:
            result = await self._search(query, locale)
            if result is not None:
                response = self._response(result, "exact")
                await CacheService.set_json(cache_key, response.model_dump(), TTL_IMAGE_SECONDS)
                return response

        fallback = await self._fallback(entity, locale) or await self._geographic(entity, locale)
        if fallback is not None:
            # Remembered for the (shorter) miss period, so the exact name is tried again later in case a photo appears.
            await CacheService.set_json(cache_key, fallback.model_dump(), TTL_IMAGE_MISS_SECONDS)
            return fallback
        await CacheService.set_json(cache_key, {"miss": True}, TTL_IMAGE_MISS_SECONDS)
        raise NotFoundError(f"No image found for '{entity}'.")
