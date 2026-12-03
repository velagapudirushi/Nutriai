from typing import Literal

from pydantic import Field, HttpUrl, model_validator

from .food import Name, Schema


class Coordinates(Schema):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class NearbyRestaurantQuery(Schema):
    center: Coordinates
    radius_m: int = Field(default=2500, gt=0, le=50_000)
    limit: int = Field(default=10, ge=1, le=20)


class RestaurantTextQuery(Schema):
    food: Name | None = None
    cuisines: list[Name] = Field(default_factory=list, max_length=5)
    city: Name | None = None
    bias: NearbyRestaurantQuery | None = None
    limit: int = Field(default=10, ge=1, le=20)

    @model_validator(mode="after")
    def require_search_terms(self) -> "RestaurantTextQuery":
        if self.food is None and not self.cuisines:
            raise ValueError("Provide a food name or cuisine")
        return self


class ExternalLink(Schema):
    provider: Literal["swiggy_food", "zomato", "blinkit", "swiggy_instamart"]
    url: HttpUrl
    kind: Literal["external_storefront"] = "external_storefront"


class RestaurantPlace(Schema):
    source: Literal["google_places"] = "google_places"
    place_id: Name
    name: Name | None = None
    coordinates: Coordinates | None = None
    rating: float | None = Field(default=None, ge=0, le=5)
    rating_count: int | None = Field(default=None, ge=0)
    address: str | None = None
    types: list[str] = Field(default_factory=list)
    google_maps_url: HttpUrl | None = None


DiscoveryStatus = Literal["ok", "not_configured", "restricted", "quota_exhausted", "unavailable"]


class RestaurantDiscovery(Schema):
    source: Literal["google_places"] = "google_places"
    status: DiscoveryStatus
    places: list[RestaurantPlace] = Field(default_factory=list)
    google_maps_search_url: HttpUrl
    ordering_links: list[ExternalLink]
    attribution: Literal["Google Maps"] = "Google Maps"
