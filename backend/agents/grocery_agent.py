from collections import defaultdict
from collections.abc import Sequence
from math import ceil

from pydantic import TypeAdapter

from backend.schemas.commerce import Cart, Product, Selection
from backend.schemas.food import Portion
from backend.tools.grocery_tools import products_for
from backend.tools.mcp_client import CommerceTools
from backend.tools.nutrition_tools import normalize
from backend.validation.budget_validator import within_budget
from backend.validation.order_validator import build_cart


async def search_groceries(tools: CommerceTools, query: str) -> list[Product]:
    return await products_for(tools, query)


async def grocery_cart(tools: CommerceTools, missing: Sequence[Portion],
                       budget_paise: int | None = None) -> Cart | None:
    if len(missing) > 25:
        raise ValueError("Provide at most 25 missing ingredients")
    needed = defaultdict(float)
    for portion in missing:
        prefix = f"{portion.preparation} " if portion.preparation != "unknown" else ""
        needed[normalize(prefix + portion.name)] += portion.grams
    if not needed:
        return None
    results = await tools.parallel([("grocery_search", {"query": name}) for name in needed])
    chosen = []
    for (name, grams), response in zip(needed.items(), results, strict=True):
        products = TypeAdapter(list[Product]).validate_python(response)
        alternatives = [(product, ceil(grams / product.package_grams)) for product in products
                        if product.available and normalize(product.name) == name
                        and ceil(grams / product.package_grams) <= 100]
        if not alternatives:
            raise ValueError(f"No available package for {name}")
        product, count = min(alternatives, key=lambda pair: (
            pair[0].price_paise * pair[1], pair[0].package_grams * pair[1], pair[0].sku,
        ))
        chosen.append(Selection(sku=product.sku, quantity=count))
    cart = await build_cart(tools, "grocery", chosen)
    if not within_budget(cart.total_paise, budget_paise):
        raise ValueError("Simulated grocery cart exceeds budget")
    return cart
