from collections.abc import Sequence
from typing import Protocol

from backend.schemas.food import Portion
from backend.schemas.nutrition import FoodRecord, NutritionLine, NutritionReport
from backend.tools.calculator_tools import aggregate, scale
from backend.tools.nutrition_tools import FoodDatabase
from backend.validation.nutrition_validator import validate_per_100g


class FoodLookup(Protocol):
    def match(self, portion: Portion) -> FoodRecord | None: ...


def calculate_nutrition(portions: Sequence[Portion], database: FoodLookup | None = None) -> NutritionReport:
    if len(portions) > 100:
        raise ValueError("Provide at most 100 portions")
    database = database or FoodDatabase()
    lines: list[NutritionLine] = []
    for value in portions:
        portion = Portion.model_validate(value)
        match = database.match(portion)
        if match:
            try:
                validate_per_100g(match.per_100g)
            except ValueError:
                match = None
        nutrients = scale(match.per_100g, portion.grams / 100) if match else None
        lines.append(NutritionLine(portion=portion, match=match, nutrients=nutrients))
    return NutritionReport(lines=lines, complete=all(line.match is not None for line in lines),
                           known_total=aggregate(line.nutrients for line in lines if line.nutrients))
