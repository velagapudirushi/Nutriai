from pathlib import Path
from datetime import date
import pytest
from streamlit.testing.v1 import AppTest

from backend.graph.state import FoodConfirmation, Request
from backend.schemas.user import Preferences, Profile
from backend.service import Principal
from streamlit_app import (
    build_settings,
    fetch_dashboard_snapshot,
    format_paise,
    make_sample_image,
    pantry_to_text,
    parse_csv_list,
    parse_pantry_text,
    run_service,
    validate_uploaded_image,
)


def test_formatting_and_parsing_helpers():
    assert format_paise(None) == "Unavailable"
    assert format_paise(23050) == "₹230.50"
    assert parse_csv_list(" vegetarian, vegan , vegetarian, ") == ["vegetarian", "vegan"]

    pantry = parse_pantry_text("cooked rice: 100\nlentils = 150\n")
    assert pantry == {"cooked rice": 100.0, "lentils": 150.0}
    assert pantry_to_text(pantry) == "cooked rice: 100\nlentils: 150"

    with pytest.raises(ValueError):
        parse_pantry_text("bad line without separator")
    with pytest.raises(ValueError):
        parse_pantry_text("rice: -10")


def test_image_validation():
    raw, mime = make_sample_image()
    validated, detected_mime = validate_uploaded_image(raw)
    assert validated == raw
    assert detected_mime == mime == "image/png"

    with pytest.raises(ValueError):
        validate_uploaded_image(b"not an image")


def test_streamlit_service_roundtrip(tmp_path):
    settings = build_settings(mock_mode=True, db_path=str(tmp_path / "test.db"))
    principal = Principal(user_id="ui-tester", scopes=frozenset({"simulate_order"}))
    day = date(2026, 12, 3)

    profile = Profile(
        age=29,
        equation_sex="male",
        weight_kg=78,
        height_cm=178,
        goal="maintenance",
        steps=8000,
        preferences=Preferences(diet=["vegetarian"], budget_paise=23000, location="Bengaluru"),
    )

    saved = run_service(
        settings,
        lambda svc: svc.run_agent(principal, "goals-1", Request(day=day, intent="goals", profile=profile)),
    )
    assert saved.status == "completed"
    assert "targets" in saved.result

    data, mime = make_sample_image()

    async def _log_food(svc):
        est = await svc.analyze_food(data, mime)
        paused = await svc.run_agent(principal, "food-1", Request(day=day, intent="food_log", estimate=est))
        assert paused.status == "waiting"
        return await svc.resume_agent(
            principal,
            "food-1",
            paused.interrupt_id,
            FoodConfirmation(confirmed=True),
        )

    logged = run_service(settings, _log_food)
    assert logged.status == "completed"

    snapshot = fetch_dashboard_snapshot(settings, principal, day)
    assert snapshot["profile"] == profile
    assert len(snapshot["history"]) == 1
    assert snapshot["progress"]["consumed"]["kcal"] > 0


def test_streamlit_apptest_renders_cleanly(tmp_path, monkeypatch):
    monkeypatch.setenv("NUTRITION_DB", str(tmp_path / "apptest.db"))
    at = AppTest.from_file(Path(__file__).resolve().parents[1] / "streamlit_app.py", default_timeout=15)
    at.run()
    assert not at.exception
    assert at.title[0].value == "Nutrition Agent"
