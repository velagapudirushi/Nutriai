import os
import re
import sqlite3
from pathlib import Path
from typing import Literal

import httpx
from dotenv import load_dotenv
from pydantic import ValidationError

from backend.config import DATA
from backend.schemas.food import Portion
from backend.schemas.nutrition import FoodRecord, Nutrients
from backend.validation.nutrition_validator import validate_per_100g

NUTRIENT_NUMBERS = {"208": ("kcal", "KCAL"), "203": ("protein", "G"),
                    "205": ("carbs", "G"), "204": ("fat", "G"), "291": ("fibre", "G")}

UsdaFailure = Literal["not_configured", "restricted", "quota_exhausted", "unavailable"]


class UsdaUnavailable(RuntimeError):
    def __init__(self, reason: UsdaFailure) -> None:
        self.reason = reason
        super().__init__(f"USDA FoodData Central: {reason}")


def normalize(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold()))


class FoodDatabase:
    def __init__(self, path: Path = DATA / "nutrition.db", *, use_usda: bool = False) -> None:
        self.path = path
        self.use_usda = use_usda

    def search(self, name: str) -> list[FoodRecord]:
        query = normalize(name)
        with sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True) as connection:
            rows = connection.execute(
                "SELECT payload FROM food_names WHERE name = ? ORDER BY preparation", (query,),
            ).fetchall()
        return [FoodRecord.model_validate_json(payload) for (payload,) in rows]

    def match(self, portion: Portion) -> FoodRecord | None:
        matches = self.search(portion.name)
        if portion.preparation != "unknown":
            matches = [record for record in matches if portion.preparation == record.preparation]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1 or not self.use_usda:
            return None
        try:
            return self.lookup_usda(portion)
        except UsdaUnavailable:
            return None

    def lookup_usda(self, portion: Portion) -> FoodRecord | None:
        """Query USDA directly, preserving unresolved or ambiguous results."""
        load_dotenv()
        key = os.getenv("USDA_API_KEY", "").strip()
        if not key:
            raise UsdaUnavailable("not_configured")

        name = normalize(portion.name)
        if not name:
            return None
        query = portion.name
        if portion.preparation != "unknown" and portion.preparation not in name.split():
            query += f" {portion.preparation}"

        try:
            with httpx.Client(base_url="https://api.nal.usda.gov/fdc/v1", timeout=6,
                              trust_env=False) as client:
                response = client.get("/foods/search", headers={"X-Api-Key": key}, params={
                    "query": query, "dataType": "SR Legacy", "pageSize": 12,
                })
                response.raise_for_status()
                foods = response.json()["foods"]
                if not isinstance(foods, list):
                    raise UsdaUnavailable("unavailable")
        except httpx.HTTPStatusError as error:
            status = error.response.status_code
            if status == 429:
                raise UsdaUnavailable("quota_exhausted") from None
            if status in {401, 403}:
                raise UsdaUnavailable("restricted") from None
            raise UsdaUnavailable("unavailable") from None
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            raise UsdaUnavailable("unavailable") from None

        exact_labels = {name}
        if portion.preparation != "unknown":
            exact_labels.add(f"{name} {portion.preparation}")
        candidates = []
        for food in foods[:12]:
            record = _usda_record(food, portion)
            if record:
                candidates.append(record)
        exact = [record for record in candidates if normalize(record.name) in exact_labels]
        matches = exact or candidates
        return matches[0] if len(matches) == 1 else None


def _usda_record(food: dict, portion: Portion) -> FoodRecord | None:
    try:
        if food["dataType"] != "SR Legacy":
            return None
        description = food["description"]
        label = normalize(description)
        pieces = [normalize(piece) for piece in description.split(",")]
        name = normalize(portion.name)
        if name not in {label, pieces[0], " ".join(pieces[:2])}:
            return None
        tokens = set(label.split())
        prep = "raw" if tokens & {"raw", "uncooked"} else "cooked" if "cooked" in tokens else "unknown"
        if portion.preparation != "unknown" and portion.preparation != prep:
            return None

        values = {}
        for entry in food["foodNutrients"]:
            target = NUTRIENT_NUMBERS.get(str(entry.get("nutrientNumber", entry.get("number"))))
            if target and entry.get("unitName", "").upper() == target[1]:
                values[target[0]] = entry.get("value", entry.get("amount"))
        if values.keys() != Nutrients.model_fields.keys():
            return None
        per_100g = Nutrients(**values)
        validate_per_100g(per_100g)
        return FoodRecord(name=description, preparation=prep, per_100g=per_100g,
                          source=f"USDA FoodData Central SR Legacy {int(food['fdcId'])}")
    except (AttributeError, KeyError, TypeError, ValueError, ValidationError):
        return None
