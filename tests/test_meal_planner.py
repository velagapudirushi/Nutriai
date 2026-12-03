from backend.agents.meal_planner import recommend_meals
from backend.schemas.user import Preferences


def test_personalization_allergy_diet_and_budget():
    plan = recommend_meals(Preferences(diet=["vegan"], allergies=["lentils"], budget_paise=8000))
    assert [option.draft.name for option in plan.options] == ["Chickpea spinach bowl"]
    assert not recommend_meals(Preferences(budget_paise=1)).options
