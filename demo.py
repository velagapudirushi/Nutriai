"""Interactive terminal demo for the local nutrition agent and MCP servers."""

import argparse
import asyncio
import os
from datetime import datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import get_args
from zoneinfo import ZoneInfo

from PIL import Image
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, FloatPrompt, Prompt
from rich.table import Table

from backend.agents.food_vision import analyze_food
from backend.config import Settings
from backend.graph.ordering_workflow import Approval, OrderRequest
from backend.graph.state import CookingAnswer, FoodConfirmation, MealSelection, Request
from backend.models.fallback import ModelUnavailable
from backend.schemas.commerce import Cart, Order, RestaurantOption, Selection
from backend.schemas.food import FoodEstimate, Portion
from backend.schemas.meal import MealPlan
from backend.schemas.nutrition import NutritionReport, Nutrients
from backend.schemas.recipe import Recipe
from backend.schemas.user import Preferences, Profile, Targets
from backend.service import Interaction, NutritionService, Principal
from backend.tools.mcp_client import ToolUnavailable
from backend.tools.restaurant_tools import menus_for

console = Console(markup=False, highlight=False)
NUTRIENTS = {
    "kcal": "Energy · kcal", "protein": "Protein · g", "carbs": "Carbohydrate · g",
    "fat": "Fat · g", "fibre": "Fibre · g",
}
MIME_TYPES = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}


def money(paise: int | None) -> str:
    return "Unavailable" if paise is None else f"₹{paise / 100:,.2f}"


def table(title: str, *columns: str) -> Table:
    result = Table(title=title, title_justify="left", box=box.SIMPLE_HEAVY, expand=True,
                   header_style="bold cyan", row_styles=["", "on grey11"])
    for name in columns:
        result.add_column(name, justify="right" if name in {
            "Rank", "Grams", "Package", "Quantity", "Price", "Unit price", "Line total",
            "Energy", "Protein", "Target", "Logged", "Remaining",
        } else "left")
    return result


def nutrition_values(nutrients: Nutrients) -> tuple[str, str]:
    return f"{nutrients.kcal:.0f} kcal", f"{nutrients.protein:.1f} g"


def completed(response: Interaction) -> dict:
    if response.status == "error":
        raise RuntimeError(response.error)
    if response.status != "completed":
        raise RuntimeError("The workflow is still waiting for input")
    return response.result


def pending(response: Interaction, kind: str) -> tuple[str, dict]:
    if response.status == "error":
        raise RuntimeError(response.error)
    if response.prompt and response.interrupt_id and response.prompt.get("kind") == kind:
        return response.interrupt_id, response.prompt
    raise RuntimeError(f"The workflow did not offer {kind.replace('_', ' ')}")


def choose(label: str, options: list[str]) -> str:
    choices = [str(index) for index in range(1, len(options) + 1)]
    index = Prompt.ask(label, choices=choices, default=choices[0], console=console)
    return options[int(index) - 1]


def image_input(path: Path | None) -> tuple[bytes, str, str]:
    if path is None:
        buffer = BytesIO()
        Image.new("RGB", (320, 240), "#f3e9ce").save(buffer, format="PNG")
        return buffer.getvalue(), "image/png", "Built-in test image"
    # Read only up to the existing vision agent's upload limit plus one byte.
    with path.open("rb") as stream:
        data = stream.read(8_000_001)
    if len(data) > 8_000_000:
        raise ValueError("Supply an image up to 8 MB")
    with Image.open(BytesIO(data)) as image:
        mime = MIME_TYPES.get(image.format or "")
    if mime is None:
        raise ValueError("Supply a JPEG, PNG or WebP photo")
    return data, mime, "Supplied food photo"


def show_profile(profile: Profile, targets: Targets) -> None:
    view = table("Saved demo profile", "Field", "Value")
    view.add_row("Goal", profile.goal.replace("_", " ").title())
    view.add_row("Age · weight · height", f"{profile.age} years · {profile.weight_kg:g} kg · {profile.height_cm:g} cm")
    view.add_row("Steps · activity", f"{profile.steps:,} · {targets.activity.title()}")
    view.add_row("Diet", ", ".join(profile.preferences.diet))
    view.add_row("Favourite ingredient", ", ".join(profile.preferences.favourites))
    view.add_row("Pantry", ", ".join(f"{name} · {grams:g} g" for name, grams in profile.preferences.pantry.items()))
    view.add_row("City · budget", f"{profile.preferences.location} · {money(profile.preferences.budget_paise)}")
    view.add_row("Daily energy target", f"{targets.daily.kcal:,.0f} kcal")
    console.print(view)


async def log_image(app: NutritionService, user: Principal, request: Request, args: argparse.Namespace) -> None:
    console.rule("2  Food image and confirmation", style="cyan")
    with console.status("Validating image bytes and running the food vision agent…", spinner="dots"):
        data, mime, label = image_input(args.image)
        if args.live_vision:
            estimate = await asyncio.to_thread(analyze_food, data, mime, models=app.models, mock=False)
        else:
            estimate = await app.analyze_food(data, mime)
        interaction = await app.run_agent(user, "food-log", request.model_copy(update={"estimate": estimate}))
    interrupt_id, prompt = pending(interaction, "food_confirmation")
    estimate = FoodEstimate.model_validate(prompt["estimate"])
    console.print(f"{label} · {mime} · {len(data):,} bytes")
    view = table("Vision estimate" if args.live_vision else "Simulated vision response",
                 "Food", "Grams", "Preparation", "Method", "Confidence")
    for item in estimate.items:
        view.add_row(item.name.title(), f"{item.grams:g}", item.preparation, item.cooking_method,
                     f"{item.confidence:.0%}" if args.live_vision else "Fixture")
    console.print(view)
    console.print(estimate.uncertainty, style="yellow")
    action = Prompt.ask("LangGraph paused for food review", choices=["accept", "edit", "skip"],
                        default="accept" if estimate.items else "edit", console=console)
    corrections = None
    if action == "edit":
        corrections = [Portion(
            name=Prompt.ask("Corrected food name", default="rice", console=console),
            grams=FloatPrompt.ask("Corrected grams", default=150.0, console=console),
            preparation=Prompt.ask("Preparation", choices=["raw", "cooked", "unknown"],
                                   default="cooked", console=console),
        )]
    result = await app.resume_agent(user, "food-log", interrupt_id, FoodConfirmation(
        confirmed=action != "skip", corrections=corrections,
    ))
    output = completed(result)
    if output.get("cancelled"):
        console.print("Food log skipped.", style="yellow")
        return
    report = NutritionReport.model_validate(output["nutrition"])
    logged = table("Logged portion estimates", "Food", "Grams", "Energy", "Protein", "Nutrition source")
    for line in report.lines:
        energy, protein = nutrition_values(line.nutrients) if line.nutrients else ("—", "—")
        source = line.match.source if line.match else "Unresolved"
        logged.add_row(line.portion.name.title(), f"{line.portion.grams:g}", energy, protein, source)
    console.print(logged)


async def show_progress(app: NutritionService, user: Principal, request: Request) -> None:
    console.rule("3  Daily nutrition and remaining targets", style="cyan")
    result = completed(await app.run_agent(user, "progress", request))
    targets = Targets.model_validate(result["targets"])
    consumed = Nutrients.model_validate(result["consumed"])
    view = table("Daily nutrition", "Nutrient", "Target", "Logged", "Remaining")
    for field, label in NUTRIENTS.items():
        view.add_row(label, f"{getattr(targets.daily, field):,.1f}", f"{getattr(consumed, field):,.1f}",
                     f"{getattr(targets.remaining, field):,.1f}")
    console.print(view)
    if not targets.intake_complete:
        console.print("Some foods were unresolved. Logged values are a subtotal.", style="yellow")


def show_cart(cart: Cart, title: str) -> None:
    view = table(title, "Item", "SKU", "Quantity", "Unit price", "Line total")
    for line in cart.lines:
        view.add_row(line.name.title(), line.sku, str(line.quantity), money(line.unit_price_paise),
                     money(line.unit_price_paise * line.quantity))
    view.add_row("Total", "", "", "", money(cart.total_paise), style="bold")
    console.print(view)


async def cook_path(app: NutritionService, interaction: Interaction,
                    user: Principal, thread: str, preferences: Preferences) -> None:
    interrupt_id, prompt = pending(interaction, "meal_selection")
    plan = MealPlan.model_validate(prompt["recommendations"]["meal_plan"])
    ranked = table("Personalized recipe recommendations", "Rank", "Recipe", "Energy", "Protein", "Estimated cost")
    for index, candidate in enumerate(plan.options, 1):
        ranked.add_row(str(index), candidate.draft.name, *nutrition_values(candidate.per_serving),
                       money(candidate.estimated_cost_paise))
    console.print(ranked)
    selection = choose("Generate recipe for rank", prompt["choices"])
    draft = next(option.draft for option in plan.options if option.draft.name == selection)
    with console.status("Generating the serving plan and checking the saved pantry…", spinner="dots"):
        recipe: Recipe = await app.generate_recipe(preferences, draft=draft)
    ingredients = table(f"{recipe.draft.name} · {recipe.draft.servings} serving · {recipe.draft.minutes} min",
                        "Ingredient", "Preparation", "Grams")
    for item in recipe.draft.ingredients:
        ingredients.add_row(item.name.title(), item.preparation, f"{item.grams:g}")
    console.print(ingredients)
    for index, step in enumerate(recipe.draft.instructions, 1):
        console.print(f"  {index}. {step}")
    if recipe.missing:
        console.print("Missing from pantry · " + ", ".join(
            f"{item.name} {item.grams:g} g" for item in recipe.missing
        ), style="yellow")

        offers = table("Instamart demo · product search via local FastMCP",
                       "Needed", "Product", "Package", "Price", "Availability")
        with console.status("Discovering Instamart demo products…", spinner="dots"):
            for item in recipe.missing:
                query = item.name if item.preparation == "unknown" else f"{item.preparation} {item.name}"
                for product in await app.search_groceries(query):
                    offers.add_row(item.name.title(), product.name.title(), f"{product.package_grams:g} g",
                                   money(product.price_paise), "In stock" if product.available else "Sold out")
        console.print(offers)

    with console.status("Resuming meal selection and comparing package costs…", spinner="dots"):
        chosen = completed(await app.resume_agent(user, thread, interrupt_id, MealSelection(selection=selection)))
    if "cart" in chosen:
        show_cart(Cart.model_validate(chosen["cart"]), "Prepared Instamart demo cart")


async def checkout(app: NutritionService, user: Principal, cart: Cart, budget: int | None) -> None:
    console.rule("Order approval", style="cyan")
    request = OrderRequest(channel=cart.channel, budget_paise=budget, idempotency_key="recording-restaurant",
                           selections=[Selection(sku=line.sku, quantity=line.quantity) for line in cart.lines])
    with console.status("Rechecking availability and preparing the order preview…", spinner="dots"):
        preview = await app.preview_order(user, "checkout", request)
    while preview.status == "waiting":
        interrupt_id, prompt = pending(preview, "order_approval")
        show_cart(Cart.model_validate(prompt["cart"]), "Simulated checkout · awaiting approval")
        approved = Confirm.ask("Approve this simulated order?", default=False, console=console)
        with console.status("Resuming LangGraph and validating the approved quote…", spinner="dots"):
            preview = await app.confirm_order(user, "checkout", interrupt_id, Approval(
                approved=approved, fingerprint=prompt["fingerprint"],
            ))
    result = completed(preview)
    if result.get("cancelled"):
        console.print("Simulated order declined. Checkout closed.", style="yellow")
        return
    order = Order.model_validate(result["order"])
    console.print(Panel(
        f"Status  {order.status.upper()}\n"
        f"Demo order ID  {order.id}\n"
        f"Simulated total  {money(order.cart.total_paise)}",
        title="Simulated order confirmation", border_style="green",
    ))


async def restaurant_path(app: NutritionService, interaction: Interaction, user: Principal,
                          thread: str, preferences: Preferences) -> None:
    with console.status("Discovering restaurants and retrieving menus via local FastMCP…", spinner="dots"):
        menu = await menus_for(app.tools, preferences.location)
    view = table(f"Swiggy Food demo · {preferences.location} menus", "Restaurant", "Meal", "Price")
    for item in menu:
        view.add_row(item.restaurant, item.name, money(item.price_paise))
    console.print(view)

    interrupt_id, prompt = pending(interaction, "meal_selection")
    ranked = table(f"Ranked meals · budget {money(preferences.budget_paise)}",
                   "Rank", "Meal", "Energy", "Protein", "Price")
    for index, option in enumerate(prompt["recommendations"]["restaurants"], 1):
        item = RestaurantOption.model_validate(option)
        ranked.add_row(str(index), item.item.name, *nutrition_values(item.nutrition), money(item.item.price_paise))
    console.print(ranked)
    console.print("Budget and diet filter the menu. With complete intake, energy and protein fit drive the rank.", style="dim")
    selection = choose("Select restaurant meal rank", prompt["choices"])
    with console.status("Resuming meal selection and preparing the restaurant cart…", spinner="dots"):
        result = completed(await app.resume_agent(user, thread, interrupt_id, MealSelection(selection=selection)))
    cart = Cart.model_validate(result["cart"])
    show_cart(cart, "Prepared Swiggy Food demo cart")
    await checkout(app, user, cart, preferences.budget_paise)


async def meal_paths(app: NutritionService, user: Principal, request: Request, preferences: Preferences) -> None:
    other_path = "order"
    for index in (1, 2):
        thread = f"meal-{index}"
        interaction = await app.run_agent(user, thread, request)
        interrupt_id, prompt = pending(interaction, "can_cook")
        console.rule(f"{index + 3}  Meal recommendation · cooking choice", style="cyan")
        if index == 1:
            path = Prompt.ask(prompt["question"], choices=["cook", "order"], default="cook", console=console)
            other_path = "order" if path == "cook" else "cook"
        else:
            path = Prompt.ask(prompt["question"] + " Explore the other path", choices=[other_path],
                              default=other_path, console=console)
        with console.status("Resuming the graph and ranking eligible meals…", spinner="dots"):
            offered = await app.resume_agent(user, thread, interrupt_id, CookingAnswer(can_cook=path == "cook"))
        if offered.status == "completed":
            console.print("No meals meet the current nutrition, diet and budget constraints.", style="yellow")
            continue
        if path == "cook":
            await cook_path(app, offered, user, thread, preferences)
        else:
            await restaurant_path(app, offered, user, thread, preferences)


async def run(args: argparse.Namespace) -> None:
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    user = Principal(user_id="recording-demo", scopes={"simulate_order"})
    vision = "Opt-in live vision" if args.live_vision else "Simulated image recognition"
    console.print(Panel(
        f"{vision} · Synthetic nutrition catalog\n"
        "Swiggy Food and Instamart · Local FastMCP catalogs and simulated checkout",
        title="Nutrition Agent | Builder Demo", border_style="cyan",
    ))
    with TemporaryDirectory(prefix="nutrition-demo-") as folder:
        settings = Settings(mock_mode=True, database=Path(folder) / "demo.db")
        async with NutritionService.open(settings) as app:
            console.rule("1  Profile and fitness goal", style="cyan")
            goals = list(get_args(Profile.model_fields["goal"].annotation))
            goal_table = table("Choose a fitness goal", "Rank", "Goal")
            for index, goal in enumerate(goals, 1):
                goal_table.add_row(str(index), goal.replace("_", " ").title())
            console.print(goal_table)
            goal = choose("Fitness goal", goals)
            budget = int(Prompt.ask("Budget per cart in rupees", choices=["210", "230"],
                                    default="230", console=console))
            preferences = Preferences(diet=["vegetarian"], favourites=["lentils"], pantry={"cooked rice": 100},
                                      budget_paise=budget * 100, location="Bengaluru")
            profile = Profile(age=30, equation_sex="male", weight_kg=80, height_cm=180, steps=10_000,
                              goal=goal, preferences=preferences)
            with console.status("Saving the profile and calculating daily targets…", spinner="dots"):
                result = completed(await app.run_agent(user, "profile", Request(
                    day=today, intent="goals", profile=profile,
                )))
            show_profile(profile, Targets.model_validate(result["targets"]))
            await log_image(app, user, Request(day=today, intent="food_log"), args)
            await show_progress(app, user, Request(day=today, intent="progress"))
            await meal_paths(app, user, Request(day=today, intent="meals", groceries=True), preferences)
    console.print(Panel(
        "Local FastMCP tools handled catalog discovery and quotes. An authorized integration can use "
        "the existing CommerceTools boundary for Swiggy Food and Instamart catalog calls.",
        title="Swiggy integration point", border_style="cyan",
    ))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, help="JPEG, PNG or WebP food photo")
    parser.add_argument("--live-vision", action="store_true",
                        help="Send the supplied photo to an explicitly enabled free-tier model")
    args = parser.parse_args()
    if args.live_vision and args.image is None:
        parser.error("--live-vision requires --image")
    os.environ["LANGSMITH_TRACING"] = "false"
    os.environ["LANGCHAIN_TRACING_V2"] = "false"
    try:
        asyncio.run(run(args))
    except (EOFError, KeyboardInterrupt):
        console.print("\nDemo stopped.", style="yellow")
        return 130
    except ModelUnavailable:
        console.print("Live vision unavailable. Check your enabled free-tier providers privately, "
                      "or rerun in simulated vision mode.", style="red")
        return 1
    except (ValueError, OSError, RuntimeError, ToolUnavailable) as error:
        # The recording receives only the error type for untrusted inputs.
        console.print(f"Demo could not continue ({type(error).__name__}). "
                      "Check the image, inputs, and local MCP setup.", style="red")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
