import asyncio
from datetime import date

import pytest

from backend.config import Settings
from backend.graph.state import CookingAnswer, FoodConfirmation, MealSelection, Request
from backend.schemas.food import FoodEstimate, Portion
from backend.service import NutritionService, Principal

DAY = date(2026, 12, 3)


def test_food_correction_persistence_and_user_isolation(tmp_path, commerce):
    async def run():
        settings = Settings(database=tmp_path / "app.db")
        user, stranger = Principal(user_id="one"), Principal(user_id="two")
        async with NutritionService.open(settings, tools=commerce) as app:
            waiting = await app.run_agent(user, "food", Request(
                message="log food", day=DAY, estimate=FoodEstimate(items=[], uncertainty="Unclear"),
            ))
            assert waiting.prompt["kind"] == "food_confirmation"
        async with NutritionService.open(settings, tools=commerce) as app:
            answer = FoodConfirmation(confirmed=True, corrections=[
                Portion(name="rice", grams=100, preparation="cooked"),
            ])
            with pytest.raises(ValueError):
                await app.resume_agent(stranger, "food", waiting.interrupt_id, answer)
            logged = await app.resume_agent(user, "food", waiting.interrupt_id, answer)
            assert logged.result["nutrition"]["known_total"]["kcal"] == 130
            for owner, total in [(user, 130), (stranger, 0)]:
                progress = await app.run_agent(owner, "progress", Request(intent="progress", day=DAY))
                assert progress.result["consumed"]["kcal"] == total
    asyncio.run(run())


@pytest.mark.parametrize("can_cook", [True, False])
def test_meal_routes_and_selection(tmp_path, commerce, can_cook):
    async def run():
        user = Principal(user_id="diner")
        async with NutritionService.open(Settings(database=tmp_path / "app.db"), tools=commerce) as app:
            question = await app.run_agent(user, "meals", Request(intent="meals", day=DAY, groceries=True))
            assert question.prompt["kind"] == "can_cook"
            offered = await app.resume_agent(user, "meals", question.interrupt_id,
                                             CookingAnswer(can_cook=can_cook))
            assert offered.prompt["kind"] == "meal_selection"
            done = await app.resume_agent(user, "meals", offered.interrupt_id,
                                         MealSelection(selection=offered.prompt["choices"][0]))
            assert done.status == "completed"
            assert done.result["cart"]["channel"] == ("grocery" if can_cook else "restaurant")
    asyncio.run(run())


def test_end_to_end_with_real_local_mcp():
    from examples.test_complete_workflow import main

    asyncio.run(main())
