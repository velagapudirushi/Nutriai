import asyncio
import json
from contextlib import asynccontextmanager

import httpx
import pytest
from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool, ToolAnnotations

from backend.config import Settings
from backend.schemas.discovery import Coordinates
from backend.schemas.nutrition import FoodRecord, Nutrients
from backend.schemas.restaurant_catalog import (
    CatalogDishQuery, CatalogMealQuery, CatalogRestaurantQuery, DishPortions,
)
from backend.schemas.user import Preferences
from backend.service import NutritionService
from backend.tools.google_places import GooglePlaces
from backend.tools.indiarestros import IndiaRestros
from backend.tools.nutrition_tools import FoodDatabase, UsdaUnavailable

RID = "IRR-G87EQHNNWP"
CENTER = Coordinates(latitude=17.437501, longitude=78.389659)

DISH = {"id": "item1", "rid": RID, "name": "Steamed rice", "price": 125.5, "currency": "INR",
        "veg": True, "r_name": "Example Kitchen", "city": "Hyderabad"}

TOOL_ARGS = {
    "search_restaurants": {"q", "city", "lat", "lon", "radius_m", "limit", "cuisine"},
    "search_dishes": {"q", "city", "veg", "max_price", "limit", "lat", "lon", "radius_m"},
    "get_restaurant": {"id"},
    "get_menu": {"id"},
}


class Session:
    def __init__(self, responses, *, read_only=True):
        self.responses = responses
        self.calls = []
        self.read_only = read_only

    async def list_tools(self):
        return ListToolsResult(tools=[
            Tool(name=name, inputSchema={"type": "object", "properties": dict.fromkeys(args, {})},
                 annotations=ToolAnnotations(readOnlyHint=self.read_only))
            for name, args in TOOL_ARGS.items()
        ])

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        value = self.responses[name]
        if isinstance(value, Exception):
            raise value
        return CallToolResult(content=[TextContent(type="text", text=json.dumps(value))])


def adapter(monkeypatch, session):
    @asynccontextmanager
    async def connect(self):
        yield session

    monkeypatch.setattr(IndiaRestros, "_session", connect)
    return IndiaRestros()


def test_catalog_wire_shapes_and_read_only_boundary(monkeypatch):
    session = Session({
        "search_restaurants": {"results": [{"id": RID, "name": "Example Kitchen", "lat": 17.4, "lon": 78.3}]},
        "get_restaurant": {"id": RID, "name": "Example Kitchen", "geo": {"type": "Point", "coordinates": [78.3, 17.4]},
                           "path": "/r/example", "sources": [{"url": "https://www.zomato.com/hyderabad/example"}]},
        "search_dishes": {"results": [DISH, {**DISH, "id": "expensive", "price": 126},
                                      {**DISH, "id": "unknown", "price": None}]},
        "get_menu": {"restaurant": RID, "name": "Example Kitchen", "url": "https://indiarestros.com/r/example/menu",
                     "source": "zomato", "source_url": "https://www.zomato.com/hyderabad/example/order",
                     "updated": "2026-10-12T14:54:15Z", "sections": [{"name": "Sides", "items": [DISH]}]},
    })
    provider = adapter(monkeypatch, session)

    async def run():
        restaurants = await provider.search_restaurants(CatalogRestaurantQuery(
            city="hyderabad", query="biryani", cuisine="south-indian", center=CENTER, radius_m=500,
        ))
        assert restaurants.data[0].coordinates.longitude == 78.3
        assert session.calls[0][1]["radius_m"] == 500
        detail = await provider.get_restaurant(RID.lower())
        assert detail.data.source_url.host == "indiarestros.com"
        assert detail.ordering_links[1].url.path == "/hyderabad/example"
        dishes = await provider.search_dishes(CatalogDishQuery(city="hyderabad", dish="rice", max_price_paise=12550))
        assert len(dishes.data) == 1
        assert dishes.data[0].recorded_price_paise == 12550
        assert dishes.data[0].menu_updated_at is None
        assert session.calls[2][1]["max_price"] == 126
        menu = await provider.get_menu(RID)
        assert menu.data.menu_updated_at.isoformat() == "2026-10-12T14:54:15+00:00"
        assert menu.data.items[0].section == "Sides"
        assert menu.data.upstream_source == "zomato"
        assert menu.ordering_links[1].url.path.endswith("/order")
        assert "delivery" not in menu.model_dump_json()
        with pytest.raises(PermissionError):
            await provider._read("report_correction", {})
        assert len(session.calls) == 4

    asyncio.run(run())


@pytest.mark.parametrize(("response", "read_only", "status"), [
    ({"restaurant": RID, "menu": None}, True, "missing_menu"),
    ({"error": "not_found"}, True, "not_found"),
    ({"restaurant": RID, "sections": "bad response"}, True, "unavailable"),
    ({"restaurant": RID, "menu": None}, False, "unavailable"),
    (ExceptionGroup("SDK", [httpx.HTTPStatusError("redacted", request=httpx.Request("POST", "https://example.test"),
                                                  response=httpx.Response(429))]), True, "rate_limited"),
])
def test_provider_failures_leave_external_fallbacks(monkeypatch, response, read_only, status):
    session = Session({"get_menu": response}, read_only=read_only)
    result = asyncio.run(adapter(monkeypatch, session).get_menu(RID))
    assert result.status == status
    assert result.data is None
    assert len(result.ordering_links) == 2
    assert len(session.calls) == int(read_only)


def test_meal_ranking_uses_google_geography_and_usda_without_guessing_composite_meals(monkeypatch, tmp_path):
    provider = adapter(monkeypatch, Session({"search_dishes": {"results": [
        {**DISH, "id": "budget", "price": 100}, DISH, {**DISH, "id": "rice3", "price": 130},
        {**DISH, "id": "composite", "name": "Mixed biryani"},
        {**DISH, "id": "nonveg", "veg": False}, {**DISH, "id": "expensive", "price": 300},
    ]}}))
    lookups = []

    def usda(self, portion):
        lookups.append(portion.name)
        if "oil" in portion.name:
            raise UsdaUnavailable("quota_exhausted")
        return FoodRecord(name=portion.name, preparation="cooked", source="USDA fixture",
                          per_100g=Nutrients(kcal=130, protein=3, carbs=27, fat=1, fibre=1))

    monkeypatch.setattr(FoodDatabase, "lookup_usda", usda)

    def maps(request):
        assert request.url.path.endswith(":searchNearby")
        assert json.loads(request.content)["locationRestriction"]["circle"]["center"] == CENTER.model_dump()
        return httpx.Response(200, json={"places": [{"id": "google-id"}]})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(maps)) as client:
            async with NutritionService.open(Settings(database=tmp_path / "app.db"),
                                             restaurant_discovery=GooglePlaces("fixture", client=client),
                                             restaurant_catalog=provider) as app:
                query = CatalogMealQuery(
                    search=CatalogDishQuery(city="hyderabad", dish="rice", center=CENTER),
                    target=Nutrients(kcal=260, protein=10, carbs=65, fat=8, fibre=4),
                    preferences=Preferences(diet=["vegetarian"], budget_paise=15000),
                    portions=[DishPortions(dish_id="item1", restaurant_id=RID, portions=[
                        {"name": "rice", "grams": 200, "preparation": "cooked"},
                    ]), DishPortions(dish_id="rice3", restaurant_id=RID, portions=[
                        {"name": "oil", "grams": 5},
                    ])],
                )
                result = await app.rank_catalog_meals(query)
                assert result.geography.places[0].place_id == "google-id"
                assert result.catalog.source == "indiarestros"
                assert [row.dish.dish_id for row in result.ranked] == ["item1", "budget"]
                assert result.ranked[0].nutrition.known_total.kcal == 260
                assert result.ranked[1].nutrition_basis == "standard_portion"
                assert [row.dish.dish_id for row in result.unestimated] == ["rice3", "composite"]
                assert result.unestimated[1].nutrition is None
                unsafe = await app.rank_catalog_meals(query.model_copy(update={
                    "preferences": Preferences(allergies=["soy"]),
                }))
                assert unsafe.dietary_evidence == "insufficient"
                assert not unsafe.ranked and not unsafe.unestimated
    asyncio.run(run())
    assert len(lookups) == 3
