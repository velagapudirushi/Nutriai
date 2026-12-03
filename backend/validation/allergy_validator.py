from backend.schemas.nutrition import NutritionReport
from backend.schemas.user import Preferences
from backend.tools.nutrition_tools import normalize

ALIASES = {"groundnut": "peanut", "groundnuts": "peanut", "peanuts": "peanut",
           "dairy": "milk", "eggs": "egg", "soybean": "soy", "soya": "soy"}


def _allergens(values: list[str]) -> set[str]:
    return {ALIASES.get(normalize(value), normalize(value)) for value in values}


def meets_constraints(report: NutritionReport, preferences: Preferences, *,
                      disclosed: list[str] | None = None, ingredient_information: bool = True) -> bool:
    allergies = _allergens(preferences.allergies)
    diet = {normalize(value) for value in preferences.diet}
    if allergies and (not ingredient_information or allergies & _allergens(disclosed or [])):
        return False
    for line in report.lines:
        record = line.match
        if allergies or diet:
            if not record or not record.verified_ingredients:
                return False
            if allergies and allergies & _allergens(record.allergens + [record.name] + record.aliases):
                return False
            if not diet.issubset({normalize(value) for value in record.diet}):
                return False
    return True
