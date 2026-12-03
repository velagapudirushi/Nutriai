from io import BytesIO

import pytest
from PIL import Image

from backend.agents.food_vision import analyze_food, prepare_image
from backend.models.model_manager import ModelManager


def test_validates_bytes_and_mime():
    data = BytesIO()
    Image.new("RGB", (5, 5)).save(data, format="PNG")
    image = data.getvalue()
    assert prepare_image(image, "image/png").startswith("data:image/png;base64,")
    for payload, mime in [(image, "image/jpeg"), (b"invalid", "image/png"), (b"", "image/png")]:
        with pytest.raises(ValueError):
            prepare_image(payload, mime)
    result = analyze_food(image, "image/png", models=ModelManager(), mock=True)
    assert result.items[0].confidence == 0
    assert "Simulated" in result.uncertainty
