from backend.schemas.nutrition import Nutrients
from backend.schemas.user import Activity, Profile, Targets
from backend.tools.calculator_tools import aggregate

FACTORS = {"sedentary": 1.2, "light": 1.375, "moderate": 1.55, "high": 1.725}


class SpecializedGuidanceRequired(ValueError):
    pass


def activity_level(steps: int | None) -> Activity:
    if steps is None or steps < 5000:
        return "sedentary"
    if steps < 7500:
        return "light"
    if steps < 12500:
        return "moderate"
    return "high"


def calculate_daily_targets(profile: Profile, consumed: Nutrients | None = None, *,
                            intake_complete: bool = True) -> Targets:
    bmi = profile.weight_kg / (profile.height_cm / 100) ** 2
    if not 19 <= profile.age <= 78 or profile.specialized_nutrition or bmi < 18.5:
        raise SpecializedGuidanceRequired("Individual nutrition guidance is required")
    activity = profile.activity or activity_level(profile.steps)
    bmr = (10 * profile.weight_kg + 6.25 * profile.height_cm - 5 * profile.age
           + (5 if profile.equation_sex == "male" else -161))
    tdee = bmr * FACTORS[activity]
    delta = {"muscle_gain": 200, "fat_loss": -min(300, tdee * 0.10),
             "maintenance": 0, "healthy_eating": 0}[profile.goal]
    calories = round(max(tdee + delta, tdee if tdee < 1500 else 1500))
    if tdee < 1500 and profile.goal == "fat_loss":
        raise SpecializedGuidanceRequired("Individual guidance is required for a lower estimated energy need")
    protein = min(profile.weight_kg * (1.4 if profile.goal == "muscle_gain" else 1.0), calories * 0.30 / 4)
    fat = calories * 0.30 / 9
    daily = Nutrients(kcal=calories, protein=protein, carbs=(calories - 4 * protein - 9 * fat) / 4,
                      fat=fat, fibre=calories * 0.014)
    consumed = consumed or aggregate([])
    remaining = Nutrients(**{key: max(0, value - getattr(consumed, key))
                             for key, value in daily.model_dump().items()})
    return Targets(bmr=bmr, tdee=tdee, activity=activity, daily=daily,
                   remaining=remaining, intake_complete=intake_complete)
