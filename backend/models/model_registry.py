from dataclasses import dataclass
from typing import Literal

Provider = Literal["gemini", "groq", "openrouter"]
Level = Literal["low", "medium", "high"]
Task = Literal["text", "structured", "vision", "vision_structured", "tools", "vision_tools"]

LEVELS = {
    "low": ("groq", "gemini", "openrouter"),
    "medium": ("gemini", "groq", "openrouter"),
    "high": ("gemini", "openrouter", "groq"),
}
REQUIREMENTS = {
    "text": set(), "structured": {"structured"}, "vision": {"image"},
    "vision_structured": {"image", "structured"}, "tools": {"tools"},
    "vision_tools": {"image", "tools"},
}
KEYS = {"gemini": "GOOGLE_API_KEY", "groq": "GROQ_API_KEY", "openrouter": "OPENROUTER_API_KEY"}


@dataclass(frozen=True)
class ModelSpec:
    provider: Provider
    model: str
    capabilities: frozenset[str]
    max_tokens: int


REGISTRY = {
    ("gemini", "gemini-3.5-flash-lite"): frozenset({"image", "structured", "tools"}),
    ("groq", "openai/gpt-oss-120b"): frozenset({"structured", "tools"}),
    ("groq", "openai/gpt-oss-20b"): frozenset({"structured", "tools"}),
    ("groq", "qwen/qwen3.8-27b"): frozenset({"image", "structured", "tools"}),
    ("openrouter", "google/gemma-4-31b-it:free"): frozenset({"image", "tools"}),
}
DEFAULTS = {
    "gemini": ("gemini-3.5-flash-lite", "gemini-3.5-flash-lite"),
    "groq": ("openai/gpt-oss-120b", "qwen/qwen3.8-27b"),
    "openrouter": ("google/gemma-4-31b-it:free", "google/gemma-4-31b-it:free"),
}
