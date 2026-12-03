def within_budget(price_paise: int | None, budget_paise: int | None) -> bool:
    return budget_paise is None or (price_paise is not None and 0 <= price_paise <= budget_paise)
