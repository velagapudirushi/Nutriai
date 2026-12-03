from collections.abc import Sequence

from backend.agents.recipe_agent import generate_recipe
from backend.schemas.meal import MealPlan
from backend.schemas.nutrition import Nutrients
from backend.schemas.recipe import RecipeDraft
from backend.schemas.user import Preferences
from backend.tools.nutrition_tools import FoodDatabase, normalize
from backend.tools.recipe_tools import recipe_catalog


def meal_score(nutrition: Nutrients, targets: Nutrients | None) -> float:
    if targets is None:
        return 0
    if targets.kcal == 0:
        return nutrition.kcal / 100
    return (abs(nutrition.kcal - targets.kcal) / max(100, targets.kcal)
            + abs(nutrition.protein - targets.protein) / max(10, targets.protein))


def recommend_meals(preferences: Preferences, *, target: Nutrients | None = None,
                    history: Sequence[str] = (), proposed: Sequence[RecipeDraft] = (),
                    database: FoodDatabase | None = None) -> MealPlan:
    favourites = {normalize(name) for name in preferences.favourites}
    recipes = {}
    for draft in [*proposed[:3], *recipe_catalog()]:
        try:
            recipe = generate_recipe(draft, preferences, database)
        except ValueError:
            continue
        if target and (recipe.per_serving.kcal > target.kcal or
                       recipe.per_serving.protein > target.protein or
                       recipe.per_serving.carbs > target.carbs or recipe.per_serving.fat > target.fat):
            continue
        recipes.setdefault(draft.name, recipe)
    ranked = sorted(recipes.values(), key=lambda recipe: (
        meal_score(recipe.per_serving, target)
        + 0.2 * history.count(recipe.draft.name)
        - 0.1 * len(favourites & {normalize(item.name) for item in recipe.draft.ingredients}),
        recipe.draft.name,
    ))
    return MealPlan(options=ranked[:3], attempts=1)
