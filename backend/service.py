import asyncio
import hashlib
import json
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import Any, Literal
from uuid import uuid4

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command
from pydantic import Field, TypeAdapter

from backend.agents.catalog_meals import discover_catalog_meals
from backend.agents.food_vision import analyze_food
from backend.agents.goal_analysis import calculate_daily_targets
from backend.agents.grocery_agent import search_groceries
from backend.agents.meal_planner import recommend_meals
from backend.agents.nutrition import calculate_nutrition
from backend.agents.recipe_agent import generate_recipe, propose_recipe
from backend.agents.restaurant_agent import search_restaurants
from backend.config import Settings
from backend.graph.memory import Memory
from backend.graph.nodes import Nodes
from backend.graph.ordering_workflow import Approval, OrderRequest, compile_ordering
from backend.graph.state import CookingAnswer, FoodConfirmation, MealSelection, Request
from backend.graph.workflow import compile_workflow
from backend.models.model_manager import ModelManager
from backend.schemas.commerce import Channel, Product, RestaurantOption
from backend.schemas.discovery import ExternalLink, NearbyRestaurantQuery, RestaurantDiscovery, RestaurantTextQuery
from backend.schemas.food import FoodEstimate, Name, Portion, Schema
from backend.schemas.meal import MealPlan
from backend.schemas.nutrition import FoodRecord, NutritionReport, Nutrients
from backend.schemas.recipe import Recipe, RecipeDraft
from backend.schemas.restaurant_catalog import (
    CatalogDishQuery, CatalogMealDiscovery, CatalogMealQuery, CatalogRestaurantQuery, CatalogResult,
    RecordedDish, RecordedMenu, RecordedRestaurant, RestaurantId,
)
from backend.schemas.user import Preferences, Profile, Targets
from backend.tools.commerce_links import commerce_links
from backend.tools.google_places import GooglePlaces, RestaurantDiscoveryProvider
from backend.tools.indiarestros import IndiaRestros, RestaurantCatalogProvider
from backend.tools.mcp_client import CommerceTools, MockMCP
from backend.tools.nutrition_tools import FoodDatabase


class Principal(Schema):
    """Identity and scopes supplied by trusted backend authentication."""

    user_id: Name
    scopes: frozenset[Literal["simulate_order"]] = frozenset()


class Interaction(Schema):
    status: Literal["completed", "waiting", "error"]
    result: dict[str, Any] = Field(default_factory=dict)
    prompt: dict[str, Any] | None = None
    interrupt_id: str | None = None
    error: str | None = None


class NutritionService:
    def __init__(self, settings: Settings, memory: Memory, saver: AsyncSqliteSaver,
                 models: ModelManager, tools: CommerceTools,
                 restaurant_discovery: RestaurantDiscoveryProvider | None = None,
                 restaurant_catalog: RestaurantCatalogProvider | None = None) -> None:
        self.settings = settings
        self.memory = memory
        self.models = models
        self.tools = tools
        self.restaurant_discovery = restaurant_discovery or GooglePlaces.from_env()
        self.restaurant_catalog = restaurant_catalog or IndiaRestros()
        self.database = FoodDatabase(use_usda=not settings.mock_mode)
        self.agent = compile_workflow(Nodes(memory, self.database, models, tools, settings.mock_mode), saver)
        self.ordering = compile_ordering(memory, tools, saver)
        self._locks = [asyncio.Lock() for _ in range(32)]

    @classmethod
    @asynccontextmanager
    async def open(cls, settings: Settings | None = None, *,
                   models: ModelManager | None = None,
                   tools: CommerceTools | None = None,
                   restaurant_discovery: RestaurantDiscoveryProvider | None = None,
                   restaurant_catalog: RestaurantCatalogProvider | None = None) -> AsyncIterator["NutritionService"]:
        settings = settings or Settings.from_env()
        memory = await asyncio.to_thread(Memory, settings.database)
        async with AsyncSqliteSaver.from_conn_string(str(settings.database)) as saver:
            yield cls(settings, memory, saver, models or ModelManager(), tools or MockMCP(),
                      restaurant_discovery, restaurant_catalog)

    async def analyze_food(self, data: bytes, mime_type: str) -> FoodEstimate:
        return await asyncio.to_thread(analyze_food, data, mime_type,
                                       models=self.models, mock=self.settings.mock_mode)

    def calculate_nutrition(self, portions: Sequence[Portion]) -> NutritionReport:
        return calculate_nutrition(portions, self.database)

    async def lookup_usda_food(self, portion: Portion) -> FoodRecord | None:
        return await asyncio.to_thread(self.database.lookup_usda, portion)

    def calculate_daily_targets(self, profile: Profile, consumed: Nutrients | None = None,
                                *, intake_complete: bool = True) -> Targets:
        return calculate_daily_targets(profile, consumed, intake_complete=intake_complete)

    def recommend_meals(self, preferences: Preferences, *, target: Nutrients | None = None,
                        history: Sequence[str] = ()) -> MealPlan:
        return recommend_meals(preferences, target=target, history=history, database=self.database)

    async def generate_recipe(self, preferences: Preferences, *, draft: RecipeDraft | None = None,
                              guidance: str = "") -> Recipe:
        if len(guidance) > 1000:
            raise ValueError("Recipe guidance must be at most 1000 characters")
        if draft is None and not self.settings.mock_mode:
            draft = await asyncio.to_thread(propose_recipe, self.models, preferences, guidance)
        if draft is not None:
            return await asyncio.to_thread(generate_recipe, draft, preferences, self.database)
        plan = await asyncio.to_thread(self.recommend_meals, preferences)
        if not plan.options:
            raise ValueError("No catalog recipe satisfies these preferences")
        return plan.options[0]

    async def search_groceries(self, query: str) -> list[Product]:
        return await search_groceries(self.tools, query)

    async def search_restaurants(self, preferences: Preferences, *,
                                 target: Nutrients | None = None) -> list[RestaurantOption]:
        return await search_restaurants(self.tools, preferences, target=target, database=self.database)

    async def discover_nearby_restaurants(self, query: NearbyRestaurantQuery) -> RestaurantDiscovery:
        return await self.restaurant_discovery.nearby(query)

    async def search_restaurant_places(self, query: RestaurantTextQuery) -> RestaurantDiscovery:
        return await self.restaurant_discovery.search(query)

    async def search_catalog_restaurants(self, query: CatalogRestaurantQuery) -> CatalogResult[list[RecordedRestaurant]]:
        return await self.restaurant_catalog.search_restaurants(query)

    async def search_catalog_dishes(self, query: CatalogDishQuery) -> CatalogResult[list[RecordedDish]]:
        return await self.restaurant_catalog.search_dishes(query)

    async def get_catalog_restaurant(self, restaurant_id: RestaurantId) -> CatalogResult[RecordedRestaurant]:
        return await self.restaurant_catalog.get_restaurant(restaurant_id)

    async def get_catalog_menu(self, restaurant_id: RestaurantId) -> CatalogResult[RecordedMenu]:
        return await self.restaurant_catalog.get_menu(restaurant_id)

    async def rank_catalog_meals(self, request: CatalogMealQuery) -> CatalogMealDiscovery:
        return await discover_catalog_meals(self.restaurant_catalog, self.restaurant_discovery, request, self.database)

    def external_commerce_links(self, channel: Channel) -> list[ExternalLink]:
        return commerce_links(channel)

    def _config(self, principal: Principal, thread_id: str, namespace: str) -> dict:
        thread_id = TypeAdapter(Name).validate_python(thread_id)
        metadata = json.dumps([namespace, principal.user_id, thread_id])
        key = hashlib.sha256(metadata.encode()).hexdigest()
        return {"configurable": {"thread_id": key}, "recursion_limit": 24}

    @staticmethod
    def _interaction(state: dict) -> Interaction:
        result = state.get("result", {})
        pending = state.get("__interrupt__", ())
        if pending:
            return Interaction(status="waiting", result=result, prompt=pending[0].value,
                               interrupt_id=pending[0].id)
        if state.get("error"):
            return Interaction(status="error", result=result, error=state["error"])
        return Interaction(status="completed", result=result)

    def _lock(self, config: dict) -> asyncio.Lock:
        return self._locks[int(config["configurable"]["thread_id"][:4], 16) % len(self._locks)]

    async def run_agent(self, principal: Principal, thread_id: str, request: Request) -> Interaction:
        config = self._config(principal, thread_id, "agent")
        async with self._lock(config):
            current = await self.agent.aget_state(config)
            if current.next:
                raise ValueError("Thread already has an unfinished workflow")
            messages = (current.values.get("messages", []) + [request.message])[-30:]
            state = await self.agent.ainvoke({
                "user": principal.user_id, "event": str(uuid4()), "request": request.model_dump(mode="json"),
                "result": {}, "error": None, "messages": messages,
            }, config)
            return self._interaction(state)

    async def resume_agent(self, principal: Principal, thread_id: str, interrupt_id: str,
                           answer: FoodConfirmation | CookingAnswer | MealSelection) -> Interaction:
        return await self._resume(self.agent, self._config(principal, thread_id, "agent"),
                                  interrupt_id, answer)

    async def preview_order(self, principal: Principal, thread_id: str, request: OrderRequest) -> Interaction:
        self._allow_order(principal)
        config = self._config(principal, thread_id, "order")
        async with self._lock(config):
            current = await self.ordering.aget_state(config)
            if current.next:
                previous = OrderRequest.model_validate(current.values["request"])
                if previous != request:
                    raise ValueError("Thread already has a pending order")
                return self._interaction({**current.values, "__interrupt__": current.interrupts})
            return self._interaction(await self.ordering.ainvoke({
                "user": principal.user_id, "request": request.model_dump(mode="json"), "changes": 0,
                "result": {}, "error": None, "answer": {},
            }, config))

    async def confirm_order(self, principal: Principal, thread_id: str, interrupt_id: str,
                            answer: Approval) -> Interaction:
        self._allow_order(principal)
        return await self._resume(self.ordering, self._config(principal, thread_id, "order"),
                                  interrupt_id, answer)

    async def _resume(self, graph, config: dict, interrupt_id: str, answer: Schema) -> Interaction:
        async with self._lock(config):
            current = await graph.aget_state(config)
            pending = current.interrupts
            if not pending or pending[0].id != interrupt_id:
                raise ValueError("No matching pending confirmation on this thread")
            expected = {"food_confirmation": FoodConfirmation, "can_cook": CookingAnswer,
                        "meal_selection": MealSelection, "order_approval": Approval}
            expected[pending[0].value["kind"]].model_validate(answer.model_dump())
            state = await graph.ainvoke(Command(resume={interrupt_id: answer.model_dump(mode="json")}), config)
            return self._interaction(state)

    @staticmethod
    def _allow_order(principal: Principal) -> None:
        if "simulate_order" not in principal.scopes:
            raise PermissionError("The authenticated user cannot submit simulated orders")
