from pathlib import Path
from streamlit.testing.v1 import AppTest


def test_streamlit_demo_cook_then_order(tmp_path, monkeypatch):
    monkeypatch.setenv("NUTRITION_DB", str(tmp_path / "streamlit.db"))
    app = AppTest.from_file(Path(__file__).resolve().parents[1] / "streamlit_app.py", default_timeout=40).run()

    def click(label):
        next(button for button in app.button if button.label == label).click().run()
        assert not app.exception

    def open_section(section):
        app.radio(key="section").set_value(section).run()
        assert not app.exception

    assert not app.exception
    click("Save Profile & Calculate Targets")
    assert any(metric.label == "Calories" for metric in app.metric)

    open_section("Food log")
    click("Use Sample Test Image")
    click("Analyze Food Image")
    click("Confirm & Log Food")
    assert any(metric.value == "195 kcal" for metric in app.metric)

    open_section("Meal planner")
    click("Recommend Next Meal")
    click("🍳 Yes, I can cook")
    click("Preview Recipe & Missing Groceries")
    assert any("Mock Instamart products" in caption.value for caption in app.caption)
    click("Confirm Recipe Selection")
    assert any(metric.label == "Cart Total (Simulated)" for metric in app.metric)

    click("Recommend Next Meal")
    click("🛵 No, find nearby restaurants")
    assert any("mock Swiggy Food MCP" in element.label for element in app.expander)
    click("Select Meal & Prepare Cart")
    click("Continue to simulated checkout")
    assert app.radio(key="section").value == "Checkout"
    click("Preview & Validate Order Cart")
    assert not any("Confirmed!" in success.value for success in app.success)
    click("✅ Approve & Place Simulated Order")
    assert any("Simulated Order Confirmed!" in success.value for success in app.success)

    click("Start fresh demo")
    assert app.radio(key="section").value == "Profile & goals"
    assert not app.metric
