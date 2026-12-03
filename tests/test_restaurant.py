import asyncio

from backend.agents.restaurant_agent import search_restaurants
from backend.schemas.user import Preferences


def test_rejects_allergens_unknown_ingredients_and_price(commerce):
    async def run():
        options = await search_restaurants(commerce, Preferences(allergies=["dairy"], budget_paise=20000))
        assert [option.item.sku for option in options] == ["demo-dal"]
        assert not await search_restaurants(commerce, Preferences(allergies=["milk"], location="Mumbai"))
        assert not await search_restaurants(commerce, Preferences(budget_paise=1))
    asyncio.run(run())
