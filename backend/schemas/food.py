from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Preparation = Literal["raw", "cooked", "unknown"]


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_assignment=True)


class Portion(Schema):
    name: Name
    grams: float = Field(gt=0, le=5000)
    preparation: Preparation = "unknown"


class Observation(Portion):
    cooking_method: Name
    confidence: float = Field(ge=0, le=1)


class FoodEstimate(Schema):
    items: list[Observation] = Field(max_length=20)
    uncertainty: Name
