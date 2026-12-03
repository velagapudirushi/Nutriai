import pytest

from backend.agents.nutrition import calculate_nutrition
from backend.schemas.food import Portion


def test_raw_cooked_missing_and_aggregated():
    report = calculate_nutrition([
        Portion(name="chawal", preparation="cooked", grams=150),
        Portion(name="rice", preparation="raw", grams=20),
        Portion(name="rice", grams=60),
    ])
    assert report.known_total.kcal == pytest.approx(268)
    assert report.known_total.protein == pytest.approx(5.9)
    assert report.known_total.fibre == pytest.approx(0.8)
    assert not report.complete
    assert report.lines[2].nutrients is None
    assert "fixture" in report.lines[0].match.source


def test_usda_fallback_does_not_accept_wrong_preparation(monkeypatch):
    import httpx

    from backend.tools.nutrition_tools import FoodDatabase, NUTRIENT_NUMBERS

    values = [120, 5, 20, 1, 3]
    nutrients = [{"nutrientNumber": number, "unitName": unit, "value": value}
                 for (number, (_, unit)), value in zip(NUTRIENT_NUMBERS.items(), values, strict=True)]
    foods = [{"description": f"quinoa, {prep}", "fdcId": index, "dataType": "SR Legacy", "foodNutrients": nutrients}
             for index, prep in enumerate(["raw", "cooked"], 1)]
    actual_client = httpx.Client

    def handler(request):
        assert request.url.host == "api.nal.usda.gov"
        assert request.headers["X-Api-Key"] == "fixture"
        assert "api_key" not in request.url.params
        return httpx.Response(200, json={"foods": foods})

    monkeypatch.setenv("USDA_API_KEY", "fixture")
    monkeypatch.setattr("backend.tools.nutrition_tools.httpx.Client",
                        lambda **kwargs: actual_client(transport=httpx.MockTransport(handler), **kwargs))
    report = calculate_nutrition([Portion(name="quinoa", grams=100, preparation="cooked")],
                                 FoodDatabase(use_usda=True))
    assert report.complete
    assert report.lines[0].match.source == "USDA FoodData Central SR Legacy 2"


@pytest.mark.parametrize(("http_status", "reason"), [(403, "restricted"), (429, "quota_exhausted"), (503, "unavailable")])
def test_usda_outage_is_typed_and_fallback_stays_unresolved(monkeypatch, http_status, reason):
    import httpx

    from backend.tools.nutrition_tools import FoodDatabase, UsdaUnavailable

    original = httpx.Client
    transport = httpx.MockTransport(lambda _: httpx.Response(http_status, text="internal details"))
    monkeypatch.setenv("USDA_API_KEY", "fixture")
    monkeypatch.setattr("backend.tools.nutrition_tools.httpx.Client",
                        lambda **kwargs: original(transport=transport, **kwargs))
    database = FoodDatabase(use_usda=True)
    portion = Portion(name="quinoa", preparation="cooked", grams=100)
    with pytest.raises(UsdaUnavailable) as caught:
        database.lookup_usda(portion)
    assert caught.value.reason == reason
    assert "internal details" not in str(caught.value)
    assert not calculate_nutrition([portion], database).complete
