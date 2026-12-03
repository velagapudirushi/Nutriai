from typing import Literal

from pydantic import Field

from .food import Name, Portion, Schema
from .nutrition import Nutrients

Channel = Literal["grocery", "restaurant"]


class Product(Schema):
    sku: Name
    name: Name
    package_grams: float = Field(gt=0, le=50000)
    price_paise: int = Field(ge=0, le=10_000_000)
    available: bool
    simulated: Literal[True] = True


class MenuItem(Schema):
    sku: Name
    restaurant: Name
    location: Name
    name: Name
    ingredients: list[Portion] = Field(min_length=1, max_length=25)
    disclosed_allergens: list[Name]
    ingredient_information: bool
    price_paise: int = Field(ge=0, le=10_000_000)
    available: bool
    simulated: Literal[True] = True


class RestaurantOption(Schema):
    item: MenuItem
    nutrition: Nutrients


class Selection(Schema):
    sku: Name
    quantity: int = Field(ge=1, le=100)


class CartLine(Selection):
    name: Name
    unit_price_paise: int = Field(ge=0, le=10_000_000)
    offer_revision: str


class Cart(Schema):
    channel: Channel
    lines: list[CartLine] = Field(min_length=1, max_length=25)
    total_paise: int = Field(ge=0)
    simulated: Literal[True] = True


class Order(Schema):
    id: Name
    status: Literal["confirmed"]
    cart: Cart
    simulated: Literal[True] = True
