from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage

from backend.models.model_manager import ModelManager
from backend.prompts.supervisor_prompt import PROMPT
from backend.schemas.food import Schema

Intent = Literal["food_log", "goals", "meals", "progress"]


class Classification(Schema):
    intent: Literal["food_log", "goals", "meals", "progress", "unsupported"]


def route(message: str, models: ModelManager, mock: bool) -> Intent:
    commands: dict[str, Intent] = {
        "log food": "food_log", "update goals": "goals", "recommend meals": "meals",
        "show progress": "progress",
    }
    if message.strip().lower() in commands:
        return commands[message.strip().lower()]
    if mock:
        raise ValueError("Choose a supported workflow or use a documented mock command")
    result = Classification.model_validate(models.invoke_with_fallback(
        [SystemMessage(content=PROMPT), HumanMessage(content=message)],
        "structured", "low", schema=Classification,
    ))
    if result.intent == "unsupported":
        raise ValueError("Unsupported nutrition intent")
    return result.intent
