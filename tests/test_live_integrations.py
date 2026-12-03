"""Opt-in probes. Never print credentials, upstream bodies, or request URLs."""

import asyncio
import os
from dataclasses import replace

import httpx
import pytest
from dotenv import load_dotenv
from langchain_core.messages import HumanMessage

from backend.models.model_manager import ModelManager
from backend.models.model_registry import DEFAULTS, KEYS
from backend.models.providers import completion, parse_message
from backend.schemas.discovery import Coordinates, NearbyRestaurantQuery
from backend.schemas.food import Portion
from backend.tools.google_places import GooglePlaces
from backend.tools.nutrition_tools import FoodDatabase, UsdaUnavailable


@pytest.mark.parametrize("provider", tuple(DEFAULTS))
def test_live_provider_completion(provider):
    load_dotenv()
    if os.getenv("RUN_LIVE_MODEL_TEST") != "1":
        pytest.skip("set RUN_LIVE_MODEL_TEST=1 for live inference")
    key = os.getenv(KEYS[provider], "").strip()
    if not key:
        pytest.skip(f"{provider} key is missing")
    enabled = {item.strip() for item in os.getenv("FREE_TIER_PROVIDERS", "").split(",")}
    if provider not in enabled:
        pytest.skip(f"{provider} free-tier inference has not been enabled")
    spec = replace(ModelManager().pick_llm(provider, "medium"), max_tokens=256)
    try:
        with httpx.Client(timeout=15, trust_env=False) as client:
            raw, _ = completion(client, spec, key, [HumanMessage(content="Reply with the word ready.")], None, None)
            assert parse_message(raw, None).content
    except httpx.HTTPStatusError as error:
        pytest.fail(f"{provider} returned HTTP {error.response.status_code}", pytrace=False)
    except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError):
        pytest.fail(f"{provider} request or response failed", pytrace=False)


def test_live_usda_food():
    load_dotenv()
    if os.getenv("RUN_LIVE_USDA_TEST") != "1":
        pytest.skip("set RUN_LIVE_USDA_TEST=1 for USDA lookup")
    if not os.getenv("USDA_API_KEY", "").strip():
        pytest.skip("USDA_API_KEY is missing")
    try:
        record = FoodDatabase().lookup_usda(Portion(name="quinoa", preparation="cooked", grams=100))
    except UsdaUnavailable as error:
        pytest.fail(f"USDA lookup failed ({error.reason})", pytrace=False)
    assert record is not None
    assert record.source.startswith("USDA FoodData Central SR Legacy ")
    assert record.per_100g.kcal > 0


def test_live_google_demo_key():
    load_dotenv()
    if os.getenv("RUN_LIVE_MAPS_TEST") != "1":
        pytest.skip("set RUN_LIVE_MAPS_TEST=1 with a no-billing Maps Demo Key")
    if not os.getenv("GOOGLE_MAPS_API_KEY", "").strip():
        pytest.skip("GOOGLE_MAPS_API_KEY is missing")
    result = asyncio.run(GooglePlaces.from_env().nearby(
        NearbyRestaurantQuery(center=Coordinates(latitude=12.9716, longitude=77.5946), limit=1),
    ))
    assert result.status == "ok", f"Google Places request status: {result.status}"


def test_live_indiarestros_hyderabad():
    from backend.schemas.restaurant_catalog import CatalogDishQuery, CatalogRestaurantQuery
    from backend.tools.indiarestros import IndiaRestros

    if os.getenv("RUN_LIVE_INDIARESTROS_TEST") != "1":
        pytest.skip("set RUN_LIVE_INDIARESTROS_TEST=1 for public MCP coverage")

    async def run():
        provider = IndiaRestros()
        restaurants = await provider.search_restaurants(CatalogRestaurantQuery(city="hyderabad", query="biryani", limit=3))
        assert restaurants.status == "ok" and restaurants.data
        dishes = await provider.search_dishes(CatalogDishQuery(city="hyderabad", dish="biryani", limit=5))
        assert dishes.status == "ok" and dishes.data
        priced = next(dish for dish in dishes.data if dish.recorded_price_paise is not None)
        detail = await provider.get_restaurant(priced.restaurant_id)
        menu = await provider.get_menu(priced.restaurant_id)
        assert detail.status == "ok" and detail.data
        assert menu.status == "ok" and menu.data and menu.data.items

    asyncio.run(run())
