import pytest

from backend.mock_mcp.food_server import restaurant_detail, restaurant_menu, restaurant_search
from backend.mock_mcp.grocery_server import grocery_detail, grocery_search


class LocalTools:
    def __init__(self):
        self.price_delta = 0
        self.available = True

    async def call(self, name, **arguments):
        tools = {tool.__name__: tool for tool in (
            restaurant_detail, restaurant_menu, restaurant_search, grocery_detail, grocery_search,
        )}
        result = tools[name](**arguments)
        if name == "grocery_detail":
            return result.model_copy(update={"price_paise": result.price_paise + self.price_delta,
                                             "available": self.available}).model_dump()
        if isinstance(result, list):
            return [item.model_dump() if hasattr(item, "model_dump") else item for item in result]
        return result.model_dump()

    async def parallel(self, calls):
        return [await self.call(name, **arguments) for name, arguments in calls]


@pytest.fixture
def commerce():
    return LocalTools()
