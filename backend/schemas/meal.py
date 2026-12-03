from pydantic import Field

from .food import Schema
from .recipe import Recipe


class MealPlan(Schema):
    options: list[Recipe]
    attempts: int = Field(ge=1, le=3)
