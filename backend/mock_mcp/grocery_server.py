from pathlib import Path

from mcp.server.fastmcp import FastMCP
from pydantic import TypeAdapter

from backend.schemas.commerce import Product
from backend.schemas.food import Name
from backend.tools.nutrition_tools import normalize

server = FastMCP("Simulated Swiggy Instamart", log_level="WARNING")


def products() -> list[Product]:
    return TypeAdapter(list[Product]).validate_json(Path(__file__).with_name("sample_products.json").read_text())


@server.tool()
def grocery_search(query: Name) -> list[Product]:
    """Search the simulated grocery catalog."""
    terms = set(normalize(query).split())
    return [product for product in products() if terms and terms <= set(normalize(product.name).split())]


@server.tool()
def grocery_detail(sku: Name) -> Product:
    """Read a simulated grocery offer."""
    for product in products():
        if product.sku == sku:
            return product
    raise ValueError("Unknown simulated grocery SKU")


if __name__ == "__main__":
    server.run()
