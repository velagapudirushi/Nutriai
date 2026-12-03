import pytest

from backend.agents.recipe_agent import generate_recipe
from backend.schemas.user import Preferences
from backend.tools.recipe_tools import recipe_catalog


def test_recipe_includes_oil_and_subtracts_pantry():
    draft = recipe_catalog()[0]
    recipe = generate_recipe(draft, Preferences(pantry={"cooked rice": 100}))
    assert recipe.per_serving.kcal == pytest.approx(459.04)
    assert recipe.missing[0].grams == 50
    with pytest.raises(ValueError):
        generate_recipe(draft, Preferences(allergies=["lentils"]))


def test_service_generates_recipe_without_draft(tmp_path):
    import asyncio

    from backend.config import Settings
    from backend.service import NutritionService

    async def run():
        async with NutritionService.open(Settings(database=tmp_path / "recipe.db")) as app:
            recipe = await app.generate_recipe(Preferences(diet=["vegan"], allergies=["lentils"]))
            assert recipe.draft.name == "Chickpea spinach bowl"

    asyncio.run(run())
