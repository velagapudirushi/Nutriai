import json

import httpx
import pytest
from langchain_core.messages import HumanMessage

from backend.models.fallback import ModelUnavailable
from backend.models.model_manager import ModelManager
from backend.schemas.food import FoodEstimate


def test_selection(monkeypatch):
    monkeypatch.delenv("GROQ_TEXT_MODEL", raising=False)
    manager = ModelManager()
    assert manager.pick_llm("groq", "low").model == "openai/gpt-oss-20b"
    assert "image" in manager.get_model("vision_structured", "high").capabilities
    for provider, level in [("invalid", "low"), ("groq", "invalid")]:
        with pytest.raises(ValueError):
            manager.pick_llm(provider, level)
    with pytest.raises(ModelUnavailable):
        manager.pick_llm("openrouter", "high", "vision_structured")


def test_rate_limit_and_structured_fallback(monkeypatch):
    monkeypatch.setenv("FREE_TIER_PROVIDERS", "gemini,groq,openrouter")
    for key in ("GOOGLE_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.setenv(key, "mock")
    monkeypatch.setenv("GEMINI_VISION_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setenv("GROQ_VISION_MODEL", "qwen/qwen3.8-27b")
    models = []
    pauses = []

    def handler(request):
        body = json.loads(request.content)
        models.append(body["model"])
        assert body["response_format"]["type"] == "json_schema"
        if len(models) == 1:
            return httpx.Response(429, headers={"retry-after": "2"})
        content = "{}" if len(models) == 2 else '{"items": [], "uncertainty": "unclear image"}'
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}],
                                         "usage": {"prompt_tokens": 10, "completion_tokens": 2}})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        manager = ModelManager(client, wait=pauses.append)
        result = manager.invoke_with_fallback([HumanMessage(content=[
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}},
        ])], "structured", "high", schema=FoodEstimate)
    assert result.items == []
    assert models == ["gemini-3.5-flash-lite", "gemini-3.5-flash-lite", "qwen/qwen3.8-27b"]
    assert pauses == [2]
    assert [event.input_tokens for event in manager.usage.snapshot()] == [10, 10]


def test_provider_opt_in(monkeypatch):
    monkeypatch.setenv("FREE_TIER_PROVIDERS", "")
    with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail("made a live request"))) as client:
        with pytest.raises(ModelUnavailable):
            ModelManager(client).invoke_with_fallback([HumanMessage(content="hi")], "text", "medium")


def test_openrouter_enforces_zero_price(monkeypatch):
    monkeypatch.setenv("FREE_TIER_PROVIDERS", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "fixture")
    monkeypatch.setenv("OPENROUTER_TEXT_MODEL", "google/gemma-4-31b-it:free")

    def handler(request):
        body = json.loads(request.content)
        assert set(body["provider"]["max_price"].values()) == {0}
        assert body["provider"]["require_parameters"]
        assert body["model"].endswith(":free")
        return httpx.Response(200, json={"choices": [{"message": {"content": "ready"}}]})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = ModelManager(client).invoke_with_fallback([HumanMessage(content="hi")], "text", "low")
    assert result.content == "ready"
