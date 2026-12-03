from datetime import date
from typing import Any, TypedDict

from pydantic import Field, StrictBool, model_validator

from backend.agents.supervisor import Intent
from backend.schemas.food import FoodEstimate, Name, Portion, Schema
from backend.schemas.user import Preferences, Profile


class Request(Schema):
    intent: Intent | None = None
    message: str = Field(default="", max_length=2000)
    day: date
    profile: Profile | None = None
    preferences: Preferences | None = None
    portions: list[Portion] | None = Field(default=None, max_length=20)
    estimate: FoodEstimate | None = None
    can_cook: StrictBool | None = None
    groceries: StrictBool = False

    @model_validator(mode="after")
    def one_food_input(self) -> "Request":
        if self.estimate is not None and self.portions is not None:
            raise ValueError("Provide either a vision estimate or manual portions")
        return self


class FoodConfirmation(Schema):
    confirmed: StrictBool
    corrections: list[Portion] | None = Field(default=None, min_length=1, max_length=20)


class CookingAnswer(Schema):
    can_cook: StrictBool


class MealSelection(Schema):
    selection: Name | None


class AgentState(TypedDict, total=False):
    user: str
    event: str
    request: dict[str, Any]
    intent: Intent
    can_cook: bool
    messages: list[str]
    result: dict[str, Any]
    error: str | None
