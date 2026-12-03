import json
import math

from langchain_core.messages import HumanMessage, SystemMessage

from backend.agents.nutrition import calculate_nutrition
from backend.models.model_manager import ModelManager
from backend.prompts.meal_planner_prompt import PROMPT as MEAL_PROMPT
from backend.prompts.recipe_prompt import PROMPT
from backend.schemas.food import Portion
from backend.schemas.recipe import Recipe, RecipeDraft
from backend.schemas.user import Preferences
from backend.tools.calculator_tools import scale
from backend.tools.nutrition_tools import FoodDatabase
from backend.tools.recipe_tools import missing_ingredients, recipe_catalog
from backend.validation.allergy_validator import meets_constraints
from backend.validation.budget_validator import within_budget


def generate_recipe(draft: RecipeDraft, preferences: Preferences,
                    database: FoodDatabase | None = None) -> Recipe:
    if any(not instruction.strip() or len(instruction) > 1000 for instruction in draft.instructions):
        raise ValueError("Recipe instructions must contain 1 to 1000 characters per step")
    report = calculate_nutrition(draft.ingredients, database)
    if not report.complete or not meets_constraints(report, preferences):
        raise ValueError("Recipe nutrition or ingredient constraints could not be validated")
    costs = [line.match.paise_per_100g if line.match else None for line in report.lines]
    cost = math.ceil(sum(price * line.portion.grams / 100 for line, price in
                         zip(report.lines, costs, strict=True) if price is not None)) if None not in costs else None
    if not within_budget(cost, preferences.budget_paise):
        raise ValueError("Recipe exceeds budget or cost is unavailable")
    canonical = [Portion(name=line.match.name, grams=line.portion.grams, preparation=line.match.preparation)
                 for line in report.lines if line.match]
    return Recipe(draft=draft, nutrition=report, per_serving=scale(report.known_total, 1 / draft.servings),
                  missing=missing_ingredients(canonical, preferences.pantry), estimated_cost_paise=cost)


def propose_recipe(models: ModelManager, preferences: Preferences, guidance: str) -> RecipeDraft:
    catalog = sorted({(item.name, item.preparation) for draft in recipe_catalog() for item in draft.ingredients})
    result = models.invoke_with_fallback(
        [SystemMessage(content=f"{PROMPT} {MEAL_PROMPT}"), HumanMessage(content=json.dumps({
            "catalog": catalog, "guidance": guidance, "diet": preferences.diet,
            "allergies": preferences.allergies, "favourites": preferences.favourites,
        }))], "structured", "medium", schema=RecipeDraft,
    )
    return RecipeDraft.model_validate(result)
