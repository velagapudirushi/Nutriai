import json
import sqlite3

from backend.config import DATA
from backend.schemas.nutrition import FoodRecord, Nutrients
from backend.tools.nutrition_tools import normalize
from backend.validation.nutrition_validator import validate_per_100g


def build() -> None:
    fixture = json.loads((DATA / "indian_foods.json").read_text())
    with sqlite3.connect(DATA / "nutrition.db") as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS food_names (name TEXT, preparation TEXT, payload TEXT, "
            "PRIMARY KEY(name, preparation))"
        )
        connection.execute("DELETE FROM food_names")
        for name, aliases, prep, values, allergens, diet, price in fixture["foods"]:
            nutrition = Nutrients(**dict(zip(Nutrients.model_fields, values, strict=True)))
            validate_per_100g(nutrition)
            record = FoodRecord(name=name, aliases=aliases, preparation=prep, per_100g=nutrition,
                                source=fixture["source"], allergens=allergens, diet=diet,
                                verified_ingredients=True, paise_per_100g=price)
            connection.executemany("INSERT INTO food_names VALUES (?, ?, ?)", [
                (label, prep, record.model_dump_json())
                for label in {normalize(value) for value in [name, *aliases]}
            ])


if __name__ == "__main__":
    build()
