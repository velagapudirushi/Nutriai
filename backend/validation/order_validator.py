import hashlib
from collections.abc import Callable, Sequence

from backend.schemas.commerce import Cart, CartLine, Channel, MenuItem, Product, Selection
from backend.tools.grocery_tools import product_detail
from backend.tools.mcp_client import CommerceTools
from backend.tools.restaurant_tools import menu_detail


def fingerprint(cart: Cart) -> str:
    return hashlib.sha256(cart.model_dump_json().encode()).hexdigest()


def offer_fingerprint(offer: MenuItem | Product) -> str:
    return hashlib.sha256(offer.model_dump_json().encode()).hexdigest()


async def build_cart(tools: CommerceTools, channel: Channel, selections: Sequence[Selection],
                     validate_offer: Callable[[MenuItem | Product], None] | None = None) -> Cart:
    if channel not in {"grocery", "restaurant"} or not 1 <= len(selections) <= 25:
        raise ValueError("Specify a catalog and 1 to 25 lines")
    if len({selection.sku for selection in selections}) != len(selections):
        raise ValueError("Duplicate cart SKUs")
    read = product_detail if channel == "grocery" else menu_detail
    lines = []
    for selection in sorted(selections, key=lambda row: row.sku):
        offer = await read(tools, selection.sku)
        if not offer.available:
            raise ValueError("A selected offer is unavailable")
        if validate_offer:
            validate_offer(offer)
        lines.append(CartLine(sku=offer.sku, quantity=selection.quantity, name=offer.name,
                              unit_price_paise=offer.price_paise, offer_revision=offer_fingerprint(offer)))
    return Cart(channel=channel, lines=lines,
                total_paise=sum(line.unit_price_paise * line.quantity for line in lines))
