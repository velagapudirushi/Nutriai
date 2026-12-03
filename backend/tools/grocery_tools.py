from pydantic import TypeAdapter

from backend.schemas.commerce import Product
from backend.tools.mcp_client import CommerceTools


async def products_for(tools: CommerceTools, query: str) -> list[Product]:
    return TypeAdapter(list[Product]).validate_python(await tools.call("grocery_search", query=query))


async def product_detail(tools: CommerceTools, sku: str) -> Product:
    product = Product.model_validate(await tools.call("grocery_detail", sku=sku))
    if product.sku != sku:
        raise ValueError("Product response does not match the requested SKU")
    return product
