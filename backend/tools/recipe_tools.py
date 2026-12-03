import json
import math

from pydantic import TypeAdapter

from backend.config import DATA
from backend.schemas.food import Portion
from backend.schemas.recipe import RecipeDraft
from backend.tools.nutrition_tools import normalize


def recipe_catalog() -> list[RecipeDraft]:
    return TypeAdapter(list[RecipeDraft]).validate_json((DATA / "recipes.json").read_text())


def missing_ingredients(ingredients: list[Portion], pantry: dict[str, float]) -> list[Portion]:
    stock = {}
    for name, grams in pantry.items():
        if not math.isfinite(grams) or grams < 0:
            raise ValueError("Pantry quantities must be nonnegative")
        key = normalize(name)
        stock[key] = stock.get(key, 0) + grams
    missing = []
    for ingredient in ingredients:
        key = normalize(f"{ingredient.preparation} {ingredient.name}")
        quantity = stock.get(key, 0)
        if quantity < ingredient.grams:
            missing.append(Portion(name=ingredient.name, grams=ingredient.grams - quantity,
                                   preparation=ingredient.preparation))
        stock[key] = max(0, quantity - ingredient.grams)
    return missing
