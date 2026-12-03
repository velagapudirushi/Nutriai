from typing import Annotated, Literal

from pydantic import Field, StrictBool

from .food import Name, Schema
from .nutrition import Nutrients

Activity = Literal["sedentary", "light", "moderate", "high"]


class Preferences(Schema):
    allergies: list[Name] = Field(default_factory=list, max_length=30)
    diet: list[Name] = Field(default_factory=list, max_length=20)
    favourites: list[Name] = Field(default_factory=list, max_length=30)
    pantry: dict[Name, Annotated[float, Field(ge=0, le=100000)]] = Field(default_factory=dict, max_length=100)
    budget_paise: int | None = Field(default=None, ge=0, le=10_000_000)
    can_cook: StrictBool | None = None
    location: Name = "Bengaluru"


class Profile(Schema):
    age: int = Field(ge=1, le=120)
    equation_sex: Literal["female", "male"]
    weight_kg: float = Field(ge=10, le=400)
    height_cm: float = Field(ge=60, le=260)
    goal: Literal["muscle_gain", "fat_loss", "maintenance", "healthy_eating"] = "maintenance"
    activity: Activity | None = None
    steps: int | None = Field(default=None, ge=0, le=100000)
    specialized_nutrition: bool = False
    preferences: Preferences = Field(default_factory=Preferences)


class Targets(Schema):
    bmr: float
    tdee: float
    activity: Activity
    daily: Nutrients
    remaining: Nutrients
    intake_complete: bool
