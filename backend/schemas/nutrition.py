from pydantic import Field

from .food import Name, Portion, Preparation, Schema


class Nutrients(Schema):
    kcal: float = Field(ge=0)
    protein: float = Field(ge=0)
    carbs: float = Field(ge=0)
    fat: float = Field(ge=0)
    fibre: float = Field(ge=0)


class FoodRecord(Schema):
    name: Name
    aliases: list[Name] = Field(default_factory=list)
    preparation: Preparation
    per_100g: Nutrients
    source: Name
    allergens: list[Name] = Field(default_factory=list)
    diet: list[Name] = Field(default_factory=list)
    verified_ingredients: bool = False
    paise_per_100g: int | None = Field(default=None, ge=0)


class NutritionLine(Schema):
    portion: Portion
    match: FoodRecord | None
    nutrients: Nutrients | None


class NutritionReport(Schema):
    lines: list[NutritionLine]
    known_total: Nutrients
    complete: bool
