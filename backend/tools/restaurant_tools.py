from urllib.parse import urlencode

from pydantic import TypeAdapter

from backend.schemas.commerce import MenuItem
from backend.schemas.food import Name
from backend.tools.mcp_client import CommerceTools
from backend.tools.nutrition_tools import normalize


async def menus_for(tools: CommerceTools, location: str) -> list[MenuItem]:
    names = TypeAdapter(list[Name]).validate_python(await tools.call("restaurant_search", location=location))
    names = list(dict.fromkeys(names))[:10]
    results = await tools.parallel([
        ("restaurant_menu", {"restaurant": name, "location": location}) for name in names
    ])
    menus = []
    for name, result in zip(names, results, strict=True):
        for item in TypeAdapter(list[MenuItem]).validate_python(result)[:50]:
            if item.restaurant == name and normalize(item.location) == normalize(location):
                menus.append(item)
    return menus


async def menu_detail(tools: CommerceTools, sku: str) -> MenuItem:
    item = MenuItem.model_validate(await tools.call("restaurant_detail", sku=sku))
    if item.sku != sku:
        raise ValueError("Restaurant response does not match the requested SKU")
    return item


def maps_link(location: str) -> str:
    return "https://www.google.com/maps/search/?" + urlencode({"api": 1, "query": f"restaurants in {location}"})
