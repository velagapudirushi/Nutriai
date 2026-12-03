import os
from typing import Protocol
from urllib.parse import urlencode

import httpx
from dotenv import load_dotenv
from pydantic import HttpUrl, ValidationError

from backend.schemas.discovery import (
    DiscoveryStatus,
    NearbyRestaurantQuery,
    RestaurantDiscovery,
    RestaurantPlace,
    RestaurantTextQuery,
)
from backend.tools.commerce_links import commerce_links

BASE_URL = "https://places.googleapis.com/v1"
# Google Demo Keys support Places (New), excluding fields such as reviews and photos.
FIELD_MASK = ",".join(f"places.{field}" for field in (
    "id", "displayName", "location", "rating", "userRatingCount", "formattedAddress", "types", "googleMapsUri",
))


class RestaurantDiscoveryProvider(Protocol):
    async def nearby(self, query: NearbyRestaurantQuery) -> RestaurantDiscovery: ...
    async def search(self, query: RestaurantTextQuery) -> RestaurantDiscovery: ...


def _coordinates(query: NearbyRestaurantQuery) -> str:
    return f"{query.center.latitude:g},{query.center.longitude:g}"


def _circle(query: NearbyRestaurantQuery) -> dict:
    return {"circle": {"center": query.center.model_dump(), "radius": query.radius_m}}


def _error_status(response: httpx.Response) -> DiscoveryStatus:
    if response.status_code == 429:
        return "quota_exhausted"
    try:
        error = response.json().get("error", {})
        reasons = {item.get("reason") for item in error.get("details", []) if isinstance(item, dict)}
        if error.get("status") == "RESOURCE_EXHAUSTED" or reasons & {
            "QUOTA_EXCEEDED", "RATE_LIMIT_EXCEEDED", "DAILY_LIMIT_EXCEEDED",
        }:
            return "quota_exhausted"
        if any(isinstance(reason, str) and (reason.startswith("API_KEY_") or reason in {
            "BILLING_DISABLED", "SERVICE_DISABLED",
        }) for reason in reasons):
            return "restricted"
    except (ValueError, AttributeError, TypeError):
        pass
    return "restricted" if response.status_code in {401, 403} else "unavailable"


class GooglePlaces:
    def __init__(self, key: str | None = None, *, client: httpx.AsyncClient | None = None) -> None:
        self._key = key.strip() if key else None
        self._client = client

    @classmethod
    def from_env(cls) -> "GooglePlaces":
        load_dotenv()
        return cls(os.getenv("GOOGLE_MAPS_API_KEY"))

    async def nearby(self, query: NearbyRestaurantQuery) -> RestaurantDiscovery:
        body = {
            "includedTypes": ["restaurant"],
            "locationRestriction": _circle(query),
            "rankPreference": "DISTANCE",
            "maxResultCount": query.limit,
        }
        return await self._search("searchNearby", body, query.limit, f"restaurants near {_coordinates(query)}")

    async def search(self, query: RestaurantTextQuery) -> RestaurantDiscovery:
        terms = " ".join(part for part in (query.food, *query.cuisines, "restaurants") if part)
        text = f"{terms} in {query.city}" if query.city else terms
        # Google ignores location bias when the search phrase already names a location.
        body = {"textQuery": text, "includedType": "restaurant", "pageSize": query.limit}
        fallback = text
        if query.bias and not query.city:
            body["locationBias"] = _circle(query.bias)
            fallback += f" near {_coordinates(query.bias)}"
        return await self._search("searchText", body, query.limit, fallback)

    async def _search(self, method: str, body: dict, limit: int, fallback: str) -> RestaurantDiscovery:
        url = "https://www.google.com/maps/search/?" + urlencode({"api": 1, "query": fallback})
        result = RestaurantDiscovery(status="not_configured", google_maps_search_url=HttpUrl(url),
                                     ordering_links=commerce_links("restaurant"))
        if not self._key:
            return result
        try:
            if self._client:
                response = await self._request(self._client, method, body)
            else:
                async with httpx.AsyncClient(timeout=8, trust_env=False) as client:
                    response = await self._request(client, method, body)
            if not response.is_success:
                result.status = _error_status(response)
                return result
            payload = response.json()
            rows = payload.get("places", [])
            if "error" in payload or not isinstance(rows, list):
                result.status = "unavailable"
                return result
        except (httpx.HTTPError, ValueError, AttributeError):
            result.status = "unavailable"
            return result

        seen = set()
        for row in rows[:limit]:
            if not isinstance(row, dict):
                continue
            display = row.get("displayName")
            try:
                place = RestaurantPlace(
                    place_id=row.get("id"), name=display.get("text") if isinstance(display, dict) else None,
                    coordinates=row.get("location"), rating=row.get("rating"), rating_count=row.get("userRatingCount"),
                    address=row.get("formattedAddress"), types=row.get("types", []),
                    google_maps_url=row.get("googleMapsUri"),
                )
            except ValidationError:
                continue
            if place.place_id not in seen:
                seen.add(place.place_id)
                result.places.append(place)
        result.status = "ok" if result.places or not rows else "unavailable"
        return result

    async def _request(self, client: httpx.AsyncClient, method: str, body: dict) -> httpx.Response:
        return await client.post(f"{BASE_URL}/places:{method}", json=body, headers={
            "X-Goog-Api-Key": self._key,
            "X-Goog-FieldMask": FIELD_MASK,
        }, follow_redirects=False)
