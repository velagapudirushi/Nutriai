import base64
from io import BytesIO

from langchain_core.messages import HumanMessage, SystemMessage
from PIL import Image, UnidentifiedImageError

from backend.models.model_manager import ModelManager
from backend.prompts.food_vision_prompt import PROMPT
from backend.schemas.food import FoodEstimate, Observation

FORMATS = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}


def prepare_image(data: bytes, mime_type: str) -> str:
    if mime_type not in FORMATS or not data or len(data) > 8_000_000:
        raise ValueError("Provide a JPEG, PNG or WebP image up to 8 MB")
    try:
        with Image.open(BytesIO(data), formats=[FORMATS[mime_type]]) as image:
            if image.width * image.height > 16_000_000 or getattr(image, "n_frames", 1) != 1:
                raise ValueError("Provide a single image of at most 16 megapixels")
            image.verify()
        with Image.open(BytesIO(data), formats=[FORMATS[mime_type]]) as image:
            image.load()
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as error:
        raise ValueError("Could not decode the declared image format") from error
    return f"data:{mime_type};base64,{base64.b64encode(data).decode('ascii')}"


def analyze_food(data: bytes, mime_type: str, *, models: ModelManager, mock: bool) -> FoodEstimate:
    url = prepare_image(data, mime_type)
    if mock:
        return FoodEstimate(
            items=[Observation(name="rice", grams=150, preparation="cooked",
                               cooking_method="boiled", confidence=0)],
            uncertainty="Simulated sample. Confirm or replace all foods and portion sizes.",
        )
    response = models.invoke_with_fallback(
        [SystemMessage(content=PROMPT), HumanMessage(content=[
            {"type": "image_url", "image_url": {"url": url}},
        ])], "vision_structured", "medium", schema=FoodEstimate,
    )
    return FoodEstimate.model_validate(response)
