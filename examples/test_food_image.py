"""Run with python -m examples.test_food_image [path-to-image]."""

import asyncio
import mimetypes
import sys
from datetime import date
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from backend.config import Settings
from backend.graph.state import FoodConfirmation, Request
from backend.service import NutritionService, Principal


async def main(image: Path | None = None) -> None:
    if image:
        data, mime = image.read_bytes(), mimetypes.guess_type(image)[0] or ""
    else:
        buffer = BytesIO()
        Image.new("RGB", (16, 16), "white").save(buffer, format="PNG")
        data, mime = buffer.getvalue(), "image/png"
    with TemporaryDirectory() as temp:
        async with NutritionService.open(Settings(database=Path(temp) / "demo.db")) as app:
            user = Principal(user_id="demo")
            estimate = await app.analyze_food(data, mime)
            preview = await app.run_agent(user, "food", Request(day=date.today(), intent="food_log",
                                                                estimate=estimate))
            assert preview.interrupt_id is not None
            print(preview.model_dump_json(indent=2))
            logged = await app.resume_agent(user, "food", preview.interrupt_id,
                                            FoodConfirmation(confirmed=True))
            print(logged.model_dump_json(indent=2))


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1]) if len(sys.argv) > 1 else None))
