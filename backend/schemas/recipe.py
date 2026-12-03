from pydantic import Field

from .food import Name, Portion, Schema
from .nutrition import NutritionReport, Nutrients


class RecipeDraft(Schema):
    name: Name
    ingredients: list[Portion] = Field(min_length=1, max_length=25)
    servings: int = Field(ge=1, le=20)
    minutes: int = Field(ge=1, le=600)
    instructions: list[str] = Field(min_length=1, max_length=30)


class Recipe(Schema):
    draft: RecipeDraft
    nutrition: NutritionReport
    per_serving: Nutrients
    missing: list[Portion]
    estimated_cost_paise: int | None
