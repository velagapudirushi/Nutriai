from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, HttpUrl, StringConstraints, model_validator

from .discovery import Coordinates, ExternalLink, RestaurantDiscovery
from .food import Name, Portion, Schema
from .nutrition import NutritionReport, Nutrients
from .user import Preferences

RestaurantId = Annotated[str, StringConstraints(
    strip_whitespace=True, to_upper=True, pattern=r"(?i)^(?:IRR-)?[A-Z0-9]{10}$",
)]
Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=60)]
CatalogStatus = Literal["ok", "not_found", "missing_menu", "rate_limited", "unavailable"]


class CatalogArea(Schema):
    city: Slug
    locality: Slug | None = None
    center: Coordinates | None = None
    radius_m: int | None = Field(default=None, ge=100, le=25_000)
    limit: int = Field(default=10, ge=1, le=20)

    @model_validator(mode="after")
    def validate_area(self) -> "CatalogArea":
        if self.center and not (6 <= self.center.latitude <= 37.5 and 67 <= self.center.longitude <= 98.5):
            raise ValueError("IndiaRestros coordinates are outside its supported bounds")
        if self.radius_m is not None and self.center is None:
            raise ValueError("Radius requires coordinates")
        return self


class CatalogRestaurantQuery(CatalogArea):
    query: Name | None = None
    cuisine: Slug | None = Field(default=None, max_length=40)


class CatalogDishQuery(CatalogArea):
    dish: Name
    vegetarian: bool | None = None
    max_price_paise: int | None = Field(default=None, ge=0, le=10_000_000)


class RecordedRestaurant(Schema):
    restaurant_id: RestaurantId
    name: Name
    city: str | None = None
    locality: str | None = None
    address: str | None = None
    cuisines: list[str] = Field(default_factory=list)
    coordinates: Coordinates | None = None
    source_url: HttpUrl | None = None
    record_updated_at: AwareDatetime | None = None


class RecordedMenuItem(Schema):
    name: Name
    section: str | None = None
    description: str | None = None
    recorded_price_paise: int | None = Field(default=None, ge=0)
    vegetarian: bool | None = None


class RecordedDish(RecordedMenuItem):
    dish_id: Name
    restaurant_id: RestaurantId
    restaurant_name: Name
    restaurant_url: HttpUrl | None = None
    menu_updated_at: AwareDatetime | None = None
    city: str | None = None
    locality: str | None = None


class RecordedMenu(Schema):
    restaurant_id: RestaurantId
    restaurant_name: Name
    items: list[RecordedMenuItem]
    source_url: HttpUrl | None = None
    upstream_source: str | None = None
    upstream_url: HttpUrl | None = None
    menu_updated_at: AwareDatetime | None = None


class CatalogResult[T](Schema):
    status: CatalogStatus
    data: T | None = None
    source: Literal["indiarestros"] = "indiarestros"
    retrieved_at: AwareDatetime
    ordering_links: list[ExternalLink]


class DishPortions(Schema):
    dish_id: Name
    restaurant_id: RestaurantId
    portions: list[Portion] = Field(min_length=1, max_length=8)


class CatalogMealQuery(Schema):
    search: CatalogDishQuery
    preferences: Preferences = Field(default_factory=Preferences)
    target: Nutrients | None = None
    portions: list[DishPortions] = Field(default_factory=list, max_length=10)


class RankedCatalogMeal(Schema):
    dish: RecordedDish
    nutrition: NutritionReport | None = None
    nutrition_basis: Literal["caller_portions", "standard_portion", "unknown"] = "unknown"
    portions: list[Portion] = Field(default_factory=list)


class CatalogMealDiscovery(Schema):
    catalog: CatalogResult[list[RecordedDish]]
    geography: RestaurantDiscovery
    dietary_evidence: Literal["sufficient_for_preferences", "insufficient"]
    ranked: list[RankedCatalogMeal]
    unestimated: list[RankedCatalogMeal]
