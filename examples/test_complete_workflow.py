"""Run with python -m examples.test_complete_workflow."""

import asyncio
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.config import Settings
from backend.graph.ordering_workflow import Approval, OrderRequest
from backend.graph.state import MealSelection, Request
from backend.schemas.commerce import Cart, Selection
from backend.schemas.food import Portion
from backend.schemas.user import Profile
from backend.service import NutritionService, Principal


async def main() -> None:
    today = date.today()
    user = Principal(user_id="demo", scopes={"simulate_order"})
    with TemporaryDirectory() as temp:
        async with NutritionService.open(Settings(database=Path(temp) / "demo.db")) as app:
            goals = await app.run_agent(user, "goals", Request(
                day=today, intent="goals", profile=Profile(
                    age=30, equation_sex="male", weight_kg=80, height_cm=180, steps=10000,
                ),
            ))
            assert goals.status == "completed"
            logged = await app.run_agent(user, "log", Request(
                day=today, intent="food_log", portions=[Portion(name="chana", grams=100, preparation="cooked")],
            ))
            assert logged.status == "completed"
            menu = await app.run_agent(user, "meals", Request(day=today, intent="meals", can_cook=False))
            assert menu.interrupt_id and menu.prompt
            selection = await app.resume_agent(user, "meals", menu.interrupt_id,
                                              MealSelection(selection=menu.prompt["choices"][0]))
            cart = Cart.model_validate(selection.result["cart"])
            request = OrderRequest(channel=cart.channel, idempotency_key="demo-order",
                                   selections=[Selection(sku=line.sku, quantity=line.quantity)
                                               for line in cart.lines])
            preview = await app.preview_order(user, "order", request)
            assert preview.interrupt_id and preview.prompt
            print(preview.model_dump_json(indent=2))
            # The scripted example explicitly approves the simulated cart.
            order = await app.confirm_order(user, "order", preview.interrupt_id,
                                            Approval(approved=True, fingerprint=preview.prompt["fingerprint"]))
            assert order.status == "completed"
            print(order.model_dump_json(indent=2))
            progress = await app.run_agent(user, "progress", Request(day=today, intent="progress"))
            print(progress.model_dump_json(indent=2))


if __name__ == "__main__":
    asyncio.run(main())
