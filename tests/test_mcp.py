import asyncio

import pytest
from pydantic import ValidationError

from backend.tools.mcp_client import MockMCP


def test_mcp_discovery_permissions_and_execution():
    async def run():
        tools = MockMCP(frozenset({"grocery_search", "restaurant_search"}))
        products, places = await tools.parallel([
            ("grocery_search", {"query": "rice"}),
            ("restaurant_search", {"location": "Bengaluru"}),
        ])
        assert products[0]["simulated"] is True
        assert places == ["Demo Bengaluru Kitchen"]
        with pytest.raises(PermissionError):
            await tools.call("checkout")
        with pytest.raises(ValidationError):
            await tools.call("grocery_search", query="")
    asyncio.run(run())


def test_commerce_router_routes_each_provider_by_channel():
    from backend.tools.mcp_client import CommerceRouter

    class Provider:
        def __init__(self, channel):
            self.channel = channel

        async def call(self, name, **arguments):
            assert name.startswith(self.channel + "_")
            return arguments

    async def run():
        router = CommerceRouter(grocery=Provider("grocery"), restaurant=Provider("restaurant"))
        assert await router.parallel([
            ("grocery_search", {"query": "  rice  "}),
            ("restaurant_search", {"location": "Bengaluru"}),
        ]) == [{"query": "rice"}, {"location": "Bengaluru"}]
        with pytest.raises(PermissionError):
            await router.call("restaurant_place_order")

    asyncio.run(run())
