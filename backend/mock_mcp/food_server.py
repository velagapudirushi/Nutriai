from pathlib import Path

from mcp.server.fastmcp import FastMCP
from pydantic import TypeAdapter

from backend.schemas.commerce import MenuItem
from backend.schemas.food import Name
from backend.tools.nutrition_tools import normalize

server = FastMCP("Simulated Swiggy Food", log_level="WARNING")


def menu() -> list[MenuItem]:
    return TypeAdapter(list[MenuItem]).validate_json(Path(__file__).with_name("sample_menus.json").read_text())


@server.tool()
def restaurant_search(location: Name) -> list[str]:
    """Find simulated restaurants in a city."""
    return sorted({item.restaurant for item in menu() if normalize(item.location) == normalize(location)})


@server.tool()
def restaurant_menu(restaurant: Name, location: Name) -> list[MenuItem]:
    """Read a simulated restaurant menu."""
    return [item for item in menu() if item.restaurant == restaurant
            and normalize(item.location) == normalize(location)]


@server.tool()
def restaurant_detail(sku: Name) -> MenuItem:
    """Read a simulated menu offer."""
    for item in menu():
        if item.sku == sku:
            return item
    raise ValueError("Unknown simulated meal SKU")


if __name__ == "__main__":
    server.run()
