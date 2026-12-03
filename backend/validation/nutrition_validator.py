from backend.schemas.nutrition import Nutrients


def validate_per_100g(values: Nutrients) -> None:
    if values.kcal > 1000 or values.protein + values.carbs + values.fat > 105:
        raise ValueError("Implausible nutrition per 100 grams")
    if values.fibre > values.carbs:
        raise ValueError("Fibre exceeds total carbohydrates")
