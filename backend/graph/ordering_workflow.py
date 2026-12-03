from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import Field, StrictBool

from backend.agents.nutrition import calculate_nutrition
from backend.schemas.commerce import Cart, MenuItem, Product, Selection
from backend.schemas.food import Name, Portion, Schema
from backend.schemas.user import Preferences
from backend.tools.mcp_client import CommerceTools, ToolUnavailable
from backend.validation.allergy_validator import meets_constraints
from backend.validation.order_validator import build_cart, fingerprint

from .memory import Memory


class OrderRequest(Schema):
    channel: Literal["grocery", "restaurant"]
    selections: list[Selection] = Field(min_length=1, max_length=25)
    idempotency_key: Name
    budget_paise: int | None = Field(default=None, ge=0)


class Approval(Schema):
    approved: StrictBool
    fingerprint: str = Field(pattern="^[0-9a-f]{64}$")


class OrderState(TypedDict, total=False):
    user: str
    request: dict
    cart: dict
    answer: dict
    changes: int
    result: dict
    error: str | None


def _validate_restrictions(offer: MenuItem | Product, preferences: Preferences) -> None:
    if not preferences.allergies and not preferences.diet:
        return
    if isinstance(offer, MenuItem):
        report = calculate_nutrition(offer.ingredients)
        accepted = meets_constraints(report, preferences, disclosed=offer.disclosed_allergens,
                                     ingredient_information=offer.ingredient_information)
    else:
        prep, _, name = offer.name.partition(" ")
        if prep not in {"raw", "cooked"}:
            raise ValueError("Grocery ingredient information is unavailable")
        report = calculate_nutrition([Portion(name=name, preparation=prep, grams=100)])
        accepted = meets_constraints(report, preferences)
    if not accepted:
        raise ValueError("Cart offer does not meet the saved dietary restrictions")


def compile_ordering(memory: Memory, tools: CommerceTools, checkpointer):
    async def quote(request: OrderRequest, user: str) -> Cart:
        profile = memory.profile(user)
        preferences = profile.preferences if profile else Preferences()

        def validate(offer: MenuItem | Product) -> None:
            _validate_restrictions(offer, preferences)

        cart = await build_cart(tools, request.channel, request.selections, validate)
        limits = [request.budget_paise, profile.preferences.budget_paise if profile else None]
        if any(limit is not None and cart.total_paise > limit for limit in limits):
            raise ValueError("Current simulated cart exceeds the budget")
        return cart

    async def preview(state: OrderState) -> OrderState:
        request = OrderRequest.model_validate(state["request"])
        try:
            prior = memory.prior_order(state["user"], request.idempotency_key)
            if prior:
                requested = sorted((line.sku, line.quantity) for line in request.selections)
                ordered = [(line.sku, line.quantity) for line in prior.cart.lines]
                if prior.cart.channel != request.channel or requested != ordered:
                    return {"error": "Idempotency key already belongs to another cart"}
                return {"result": {"order": prior.model_dump(mode="json")}}
            cart = await quote(request, state["user"])
            return {"cart": cart.model_dump(mode="json")}
        except (ValueError, ToolUnavailable) as error:
            return {"error": str(error)}

    def ask(state: OrderState) -> OrderState:
        cart = Cart.model_validate(state["cart"])
        answer = Approval.model_validate(interrupt({
            "kind": "order_approval", "cart": state["cart"], "fingerprint": fingerprint(cart),
        }))
        if not answer.approved:
            return {"result": {"cancelled": True}}
        if answer.fingerprint != fingerprint(cart):
            return {"error": "Approval does not match the displayed cart"}
        return {"answer": answer.model_dump()}

    async def place(state: OrderState) -> OrderState:
        request = OrderRequest.model_validate(state["request"])
        try:
            current = await quote(request, state["user"])
            if fingerprint(current) != state["answer"]["fingerprint"]:
                if state["changes"] >= 2:
                    return {"error": "Cart changed repeatedly. Start a new preview."}
                return {"cart": current.model_dump(mode="json"), "changes": state["changes"] + 1,
                        "answer": {}}
            order = memory.confirm_simulated_order(state["user"], request.idempotency_key, current)
            return {"result": {"order": order.model_dump(mode="json")}}
        except (ValueError, ToolUnavailable) as error:
            return {"error": str(error)}

    def terminal(state: OrderState) -> bool:
        return state["error"] is not None or bool(state["result"])

    graph = StateGraph(OrderState)
    graph.add_node("preview", preview)
    graph.add_node("ask", ask)
    graph.add_node("place", place)
    graph.add_edge(START, "preview")
    graph.add_conditional_edges("preview", terminal, {True: END, False: "ask"})
    graph.add_conditional_edges("ask", terminal, {True: END, False: "place"})
    graph.add_conditional_edges("place", terminal, {True: END, False: "ask"})
    return graph.compile(checkpointer=checkpointer)
