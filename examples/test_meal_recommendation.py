"""Run with python -m examples.test_meal_recommendation."""

import asyncio
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.config import Settings
from backend.graph.state import CookingAnswer, Request
from backend.schemas.user import Preferences
from backend.service import NutritionService, Principal


async def main() -> None:
    with TemporaryDirectory() as temp:
        async with NutritionService.open(Settings(database=Path(temp) / "demo.db")) as app:
            user = Principal(user_id="demo")
            question = await app.run_agent(user, "meals", Request(day=date.today(), intent="meals",
                                                                  preferences=Preferences(diet=["vegan"])))
            assert question.interrupt_id is not None
            print(question.model_dump_json(indent=2))
            menu = await app.resume_agent(user, "meals", question.interrupt_id, CookingAnswer(can_cook=True))
            print(menu.model_dump_json(indent=2))


if __name__ == "__main__":
    asyncio.run(main())
