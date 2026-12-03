from backend.agents.meal_planner import meal_score
from backend.agents.nutrition import calculate_nutrition
from backend.schemas.commerce import RestaurantOption
from backend.schemas.nutrition import Nutrients
from backend.schemas.user import Preferences
from backend.tools.mcp_client import CommerceTools
from backend.tools.nutrition_tools import FoodDatabase
from backend.tools.restaurant_tools import menus_for
from backend.validation.allergy_validator import meets_constraints
from backend.validation.budget_validator import within_budget


async def search_restaurants(tools: CommerceTools, preferences: Preferences, *,
                             target: Nutrients | None = None,
                             database: FoodDatabase | None = None) -> list[RestaurantOption]:
    options = []
    for item in await menus_for(tools, preferences.location):
        if not item.available or not within_budget(item.price_paise, preferences.budget_paise):
            continue
        report = calculate_nutrition(item.ingredients, database)
        if not report.complete or not meets_constraints(
            report, preferences, disclosed=item.disclosed_allergens,
            ingredient_information=item.ingredient_information,
        ):
            continue
        if target and any(getattr(report.known_total, field) > getattr(target, field)
                          for field in ("kcal", "protein", "carbs", "fat")):
            continue
        options.append(RestaurantOption(item=item, nutrition=report.known_total))
    return sorted(options, key=lambda option: (
        meal_score(option.nutrition, target), option.item.price_paise, option.item.sku,
    ))[:10]
