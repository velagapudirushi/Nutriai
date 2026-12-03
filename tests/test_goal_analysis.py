import pytest

from backend.agents.goal_analysis import SpecializedGuidanceRequired, calculate_daily_targets
from backend.schemas.user import Profile


def profile(**overrides):
    return Profile(**{**dict(age=30, equation_sex="male", weight_kg=75, height_cm=175), **overrides})


def test_no_double_counting_and_goal_changes():
    sedentary = calculate_daily_targets(profile(activity="sedentary", steps=15000))
    inferred = calculate_daily_targets(profile(steps=15000, goal="muscle_gain"))
    assert sedentary.bmr == pytest.approx(1698.75)
    assert sedentary.tdee == pytest.approx(1698.75 * 1.2)
    assert inferred.activity == "high"
    assert inferred.daily.kcal > inferred.tdee
    fat_loss = calculate_daily_targets(profile(goal="fat_loss"), sedentary.daily)
    assert fat_loss.remaining.kcal == 0


@pytest.mark.parametrize("override", [{"age": 17}, {"specialized_nutrition": True}, {"weight_kg": 45}])
def test_safety(override):
    with pytest.raises(SpecializedGuidanceRequired):
        calculate_daily_targets(profile(**override))
