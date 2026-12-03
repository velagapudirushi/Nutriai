import asyncio
import json
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from backend.config import Settings
from backend.schemas.discovery import Coordinates, NearbyRestaurantQuery, RestaurantTextQuery
from backend.service import NutritionService
from backend.tools.google_places import GooglePlaces

CENTER = Coordinates(latitude=12.9716, longitude=77.5946)


def test_nearby_and_text_service_keep_place_data_separate_from_catalogs(tmp_path):
    def handler(request):
        assert request.headers["x-goog-api-key"] == "demo-fixture"
        assert not request.url.query
        fields = request.headers["x-goog-fieldmask"].split(",")
        assert "places.rating" in fields
        assert not {"places.reviews", "places.photos", "places.priceLevel"}.intersection(fields)
        body = json.loads(request.content)
        if request.url.path.endswith(":searchNearby"):
            assert body["includedTypes"] == ["restaurant"]
            assert body["locationRestriction"]["circle"] == {"center": CENTER.model_dump(), "radius": 2500}
        else:
            assert request.url.path.endswith(":searchText")
            assert body["textQuery"] == "dosa South Indian restaurants"
            assert body["locationBias"]["circle"]["center"] == CENTER.model_dump()
        return httpx.Response(200, json={"places": [{
            "id": "test-place", "displayName": {"text": "Demo Test Place"}, "location": CENTER.model_dump(),
            "rating": 4.2, "userRatingCount": 20, "formattedAddress": "Test address",
            "types": ["restaurant"], "menu": ["ignore"], "price": 123,
        }, {"id": "partial-place"}]})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            async with NutritionService.open(
                Settings(database=tmp_path / "app.db"),
                restaurant_discovery=GooglePlaces("demo-fixture", client=client),
            ) as app:
                nearby = await app.discover_nearby_restaurants(NearbyRestaurantQuery(center=CENTER))
                assert nearby.status == "ok"
                assert nearby.source == "google_places"
                assert nearby.places[0].rating == 4.2
                assert nearby.places[0].coordinates == CENTER
                assert nearby.places[1].rating is None
                assert "menu" not in nearby.places[0].model_dump()
                assert "price" not in nearby.places[0].model_dump()
                assert {link.provider for link in nearby.ordering_links} == {"swiggy_food", "zomato"}
                assert {link.provider for link in app.external_commerce_links("grocery")} == {"blinkit", "swiggy_instamart"}
                text = await app.search_restaurant_places(RestaurantTextQuery(
                    food="dosa", cuisines=["South Indian"], bias=NearbyRestaurantQuery(center=CENTER),
                ))
                assert text.places == nearby.places

    asyncio.run(run())


@pytest.mark.parametrize(("code", "reason", "status"), [
    (403, "API_KEY_SERVICE_BLOCKED", "restricted"),
    (400, "API_KEY_INVALID", "restricted"),
    (429, "", "quota_exhausted"),
    (403, "QUOTA_EXCEEDED", "quota_exhausted"),
    (503, "", "unavailable"),
])
def test_maps_failures_return_fallbacks_without_retries_or_provider_messages(code, reason, status):
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        assert json.loads(request.content)["textQuery"] == "chole & bhature restaurants in Bengaluru"
        return httpx.Response(code, json={"error": {"details": [{"reason": reason}], "message": "private detail"}})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            result = await GooglePlaces("fixture", client=client).search(
                RestaurantTextQuery(food="chole & bhature", city="Bengaluru"),
            )
            assert result.status == status
            assert not result.places
            parsed_query = parse_qs(urlsplit(str(result.google_maps_search_url)).query)
            assert parsed_query["query"] == ["chole & bhature restaurants in Bengaluru"]
            assert result.ordering_links
            assert "private detail" not in result.model_dump_json()

    asyncio.run(run())
    assert calls == 1


def test_missing_maps_key_remains_offline():
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: pytest.fail("unexpected HTTP request"))) as client:
            result = await GooglePlaces(client=client).nearby(NearbyRestaurantQuery(center=CENTER))
            assert result.status == "not_configured"
            assert not result.places
            assert result.google_maps_search_url.host == "www.google.com"

    asyncio.run(run())
