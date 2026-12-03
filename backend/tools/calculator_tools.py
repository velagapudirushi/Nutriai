from collections.abc import Iterable

from backend.schemas.nutrition import Nutrients


def scale(values: Nutrients, multiplier: float) -> Nutrients:
    return Nutrients(**{key: value * multiplier for key, value in values.model_dump().items()})


def aggregate(items: Iterable[Nutrients]) -> Nutrients:
    entries = list(items)
    return Nutrients(**{key: sum(getattr(item, key) for item in entries)
                        for key in Nutrients.model_fields})
