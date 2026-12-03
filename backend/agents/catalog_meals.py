import asyncio

from backend.agents.meal_planner import meal_score
from backend.agents.nutrition import calculate_nutrition
from backend.schemas.discovery import NearbyRestaurantQuery, RestaurantTextQuery
from backend.schemas.food import Portion
from backend.schemas.nutrition import FoodRecord
from backend.schemas.restaurant_catalog import (
    CatalogMealDiscovery, CatalogMealQuery, RankedCatalogMeal, RecordedDish,
)
from backend.tools.google_places import RestaurantDiscoveryProvider
from backend.tools.indiarestros import RestaurantCatalogProvider
from backend.tools.nutrition_tools import FoodDatabase, UsdaUnavailable, normalize
from backend.validation.budget_validator import within_budget

RICE = Portion(name="Rice, white, long-grain, regular, enriched, cooked", preparation="cooked", grams=150)
STANDARD_PORTIONS = {"steamed rice": RICE, "plain rice": RICE}
NUTRIENT_CEILINGS = ("kcal", "protein", "carbs", "fat")


class _UsdaMealLookup:
    def __init__(self, database: FoodDatabase) -> None:
        self.database = database
        self.cache: dict[tuple[str, str], FoodRecord | None] = {}
        self.unavailable = False

    def match(self, portion: Portion) -> FoodRecord | None:
        key = (normalize(portion.name), portion.preparation)
        if key not in self.cache and len(self.cache) < 12 and not self.unavailable:
            try:
                self.cache[key] = self.database.lookup_usda(portion)
            except UsdaUnavailable:
                self.unavailable = True
        return self.cache.get(key)


def _rank(dishes: list[RecordedDish], request: CatalogMealQuery, database: FoodDatabase) -> tuple[
    list[RankedCatalogMeal], list[RankedCatalogMeal],
]:
    preferences = request.preferences
    diets = {normalize(tag) for tag in preferences.diet}
    # The provider supplies a vegetarian marker, with no verified ingredient or allergen inventory.

    overrides = {
        (item.restaurant_id.removeprefix("IRR-"), item.dish_id): item.portions for item in request.portions
    }
    lookup = _UsdaMealLookup(database)
    ranked = []
    unestimated = []
    for dish in dishes:
        if diets and dish.vegetarian is not True:
            continue
        if not within_budget(dish.recorded_price_paise, preferences.budget_paise):
            continue

        key = (dish.restaurant_id.removeprefix("IRR-"), dish.dish_id)
        standard = STANDARD_PORTIONS.get(normalize(dish.name))
        if key in overrides:
            item = RankedCatalogMeal(dish=dish, portions=overrides[key], nutrition_basis="caller_portions")
        elif standard is not None:
            item = RankedCatalogMeal(dish=dish, portions=[standard.model_copy()], nutrition_basis="standard_portion")
        else:
            unestimated.append(RankedCatalogMeal(dish=dish))
            continue

        item.nutrition = calculate_nutrition(item.portions, lookup)
        if not item.nutrition.complete:
            unestimated.append(item)
            continue
        total = item.nutrition.known_total
        if request.target and any(getattr(total, field) > getattr(request.target, field) for field in NUTRIENT_CEILINGS):
            continue
        ranked.append(item)

    ranked.sort(key=lambda item: (
        meal_score(item.nutrition.known_total, request.target),
        item.dish.recorded_price_paise is None, item.dish.recorded_price_paise or 0, item.dish.dish_id,
    ))
    return ranked, unestimated


async def discover_catalog_meals(catalog: RestaurantCatalogProvider, geography: RestaurantDiscoveryProvider,
                                 request: CatalogMealQuery, database: FoodDatabase) -> CatalogMealDiscovery:
    query = request.search
    if query.center:
        places = geography.nearby(NearbyRestaurantQuery(
            center=query.center, radius_m=query.radius_m or 3000, limit=query.limit,
        ))
    else:
        places = geography.search(RestaurantTextQuery(food=query.dish, city=query.city.replace("-", " "),
                                                      limit=query.limit))
    diets = {normalize(tag) for tag in request.preferences.diet}
    sufficient = not request.preferences.allergies and diets <= {"vegetarian"}
    budgets = [budget for budget in (query.max_price_paise, request.preferences.budget_paise) if budget is not None]
    dish_query = query.model_copy(update={
        "vegetarian": True if diets == {"vegetarian"} else query.vegetarian,
        "max_price_paise": min(budgets) if budgets else None,
    })
    dishes, google = await asyncio.gather(catalog.search_dishes(dish_query), places)
    ranked, unestimated = [], []
    if sufficient:
        ranked, unestimated = await asyncio.to_thread(_rank, dishes.data or [], request, database)
    return CatalogMealDiscovery(
        catalog=dishes, geography=google, ranked=ranked, unestimated=unestimated,
        dietary_evidence="sufficient_for_preferences" if sufficient else "insufficient",
    )
