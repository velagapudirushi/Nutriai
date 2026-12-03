import asyncio
from typing import Any

from langgraph.types import interrupt

from backend.agents.goal_analysis import SpecializedGuidanceRequired, calculate_daily_targets
from backend.agents.grocery_agent import grocery_cart
from backend.agents.meal_planner import recommend_meals
from backend.agents.nutrition import calculate_nutrition
from backend.agents.recipe_agent import propose_recipe
from backend.agents.restaurant_agent import search_restaurants
from backend.agents.supervisor import route
from backend.models.fallback import ModelUnavailable
from backend.models.model_manager import ModelManager
from backend.schemas.commerce import MenuItem, Selection
from backend.schemas.food import Portion
from backend.schemas.meal import MealPlan
from backend.schemas.nutrition import Nutrients
from backend.schemas.user import Preferences
from backend.tools.calculator_tools import aggregate, scale
from backend.tools.mcp_client import CommerceTools, ToolUnavailable
from backend.tools.nutrition_tools import FoodDatabase
from backend.tools.restaurant_tools import maps_link
from backend.validation.order_validator import build_cart, offer_fingerprint

from .memory import Memory
from .state import AgentState, CookingAnswer, FoodConfirmation, MealSelection, Request


class Nodes:
    def __init__(self, memory: Memory, database: FoodDatabase, models: ModelManager,
                 tools: CommerceTools, mock: bool) -> None:
        self.memory = memory
        self.database = database
        self.models = models
        self.tools = tools
        self.mock = mock

    def supervisor(self, state: AgentState) -> AgentState:
        request = Request.model_validate(state["request"])
        try:
            intent = request.intent or route(request.message, self.models, self.mock)
        except (ValueError, ModelUnavailable) as error:
            return {"error": str(error)}
        return {"intent": intent}

    def log_food(self, state: AgentState) -> AgentState:
        request = Request.model_validate(state["request"])
        portions = request.portions
        if request.estimate:
            response = FoodConfirmation.model_validate(interrupt({
                "kind": "food_confirmation", "estimate": request.estimate.model_dump(mode="json"),
            }))
            if not response.confirmed:
                return {"result": {"cancelled": True}}
            portions = response.corrections or [
                Portion(name=item.name, grams=item.grams, preparation=item.preparation)
                for item in request.estimate.items
            ]
        if not portions:
            return {"error": "Provide at least one confirmed portion"}
        report = calculate_nutrition(portions, self.database)
        self.memory.log(state["user"], state["event"], request.day.isoformat(), report)
        return {"result": {"nutrition": report.model_dump(mode="json")}}

    def goals(self, state: AgentState) -> AgentState:
        profile = Request.model_validate(state["request"]).profile
        if profile is None:
            return {"error": "Provide a profile to update goals"}
        self.memory.save_profile(state["user"], profile)
        return self.progress(state)

    def progress(self, state: AgentState) -> AgentState:
        request = Request.model_validate(state["request"])
        history = self.memory.nutrition_history(state["user"], request.day.isoformat())
        consumed = aggregate(report.known_total for report in history)
        complete = all(report.complete for report in history)
        result: dict[str, Any] = {"day": request.day.isoformat(), "consumed": consumed.model_dump(),
                                  "complete": complete, "logs": len(history)}
        profile = self.memory.profile(state["user"])
        if profile:
            try:
                targets = calculate_daily_targets(profile, consumed, intake_complete=complete)
                result["targets"] = targets.model_dump()
            except SpecializedGuidanceRequired as error:
                result["guidance"] = str(error)
        return {"result": result}

    def preferences(self, state: AgentState, request: Request) -> Preferences:
        profile = self.memory.profile(state["user"])
        saved = profile.preferences if profile else Preferences()
        if request.preferences is None:
            return saved
        # Temporary preferences can add restrictions without dropping stored allergies or diet.
        overrides = request.preferences.model_dump(exclude_unset=True)
        overrides["allergies"] = list(dict.fromkeys(saved.allergies + request.preferences.allergies))
        overrides["diet"] = list(dict.fromkeys(saved.diet + request.preferences.diet))
        return Preferences.model_validate({**saved.model_dump(), **overrides})

    def ask_to_cook(self, state: AgentState) -> AgentState:
        request = Request.model_validate(state["request"])
        can_cook = request.can_cook
        if can_cook is None:
            can_cook = self.preferences(state, request).can_cook
        if can_cook is None:
            can_cook = CookingAnswer.model_validate(interrupt({
                "kind": "can_cook", "question": "Can you cook this meal?",
            })).can_cook
        return {"can_cook": can_cook}

    def meal_target(self, state: AgentState) -> Nutrients | None:
        targets = self.progress(state)["result"].get("targets")
        if targets and targets["intake_complete"]:
            daily = scale(Nutrients.model_validate(targets["daily"]), 1 / 3)
            remaining = Nutrients.model_validate(targets["remaining"])
            return Nutrients(**{field: min(getattr(daily, field), getattr(remaining, field))
                                for field in Nutrients.model_fields})
        return None

    async def recipes(self, state: AgentState) -> AgentState:
        request = Request.model_validate(state["request"])
        preferences = self.preferences(state, request)
        history = self.memory.meal_history(state["user"])
        target = self.meal_target(state)
        plan = recommend_meals(preferences, target=target, history=history, database=self.database)
        if not plan.options and not self.mock:
            # A small, fixed replan budget applies when the catalog cannot satisfy constraints.
            for attempt, guidance in enumerate(("Find a compatible recipe", "Try a smaller, simpler recipe"), 2):
                try:
                    draft = await asyncio.to_thread(propose_recipe, self.models, preferences,
                                                    f"{guidance}. Target: {target}")
                except ModelUnavailable:
                    plan.attempts = attempt
                    break
                plan = recommend_meals(preferences, target=target, history=history,
                                       proposed=[draft], database=self.database)
                plan.attempts = attempt
                if plan.options:
                    break
        return {"result": {"meal_plan": plan.model_dump(mode="json")}}

    async def restaurants(self, state: AgentState) -> AgentState:
        request = Request.model_validate(state["request"])
        preferences = self.preferences(state, request)
        try:
            options = await search_restaurants(self.tools, preferences, target=self.meal_target(state),
                                               database=self.database)
        except (ToolUnavailable, ValueError) as error:
            return {"error": str(error)}
        return {"result": {"restaurants": [option.model_dump(mode="json") for option in options],
                           "maps_link": maps_link(preferences.location)}}

    async def select_meal(self, state: AgentState) -> AgentState:
        if state["error"]:
            return {}
        result = state["result"]
        request = Request.model_validate(state["request"])
        if state["can_cook"]:
            options = MealPlan.model_validate(result["meal_plan"]).options
            selections = {option.draft.name: option for option in options}
        else:
            selections = {option["item"]["sku"]: option for option in result["restaurants"]}
        if not selections:
            return {}
        key = MealSelection.model_validate(interrupt({
            "kind": "meal_selection", "choices": list(selections), "recommendations": result,
        })).selection
        if key is None:
            return {}
        if key not in selections:
            return {"error": "Selection must be one of the offered meals"}
        selected = selections[key]
        result = {**result, "selected_meal": key}
        try:
            if state["can_cook"] and request.groceries:
                cart = await grocery_cart(self.tools, selected.missing,
                                          self.preferences(state, request).budget_paise)
                if cart:
                    result["cart"] = cart.model_dump()
            elif not state["can_cook"]:
                cart = await build_cart(self.tools, "restaurant", [Selection(sku=key, quantity=1)])
                if cart.lines[0].offer_revision != offer_fingerprint(MenuItem.model_validate(selected["item"])):
                    return {"error": "Restaurant offer changed. Request an updated recommendation."}
                result["cart"] = cart.model_dump()
        except (ValueError, ToolUnavailable) as error:
            return {"error": str(error), "result": result}
        name = key if state["can_cook"] else selected["item"]["name"]
        self.memory.remember_meal(state["user"], state["event"], request.day.isoformat(), name)
        return {"result": result}
