import asyncio

import pytest

from backend.agents.grocery_agent import grocery_cart
from backend.schemas.food import Portion


def test_package_cost_and_budget(commerce):
    async def run():
        missing = [Portion(name="rice", grams=300, preparation="cooked")]
        cart = await grocery_cart(commerce, missing, 5000)
        assert cart.lines[0].sku == "rice-500"
        assert cart.lines[0].quantity == 1
        assert cart.total_paise == 4500
        with pytest.raises(ValueError, match="budget"):
            await grocery_cart(commerce, missing, 4000)
    asyncio.run(run())
