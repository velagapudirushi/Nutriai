import os
from collections.abc import Callable
from time import sleep

import httpx
from dotenv import load_dotenv
from langchain_core.messages import AIMessage, BaseMessage
from pydantic import BaseModel

from .fallback import ModelUnavailable, retry_delay
from .model_registry import DEFAULTS, KEYS, LEVELS, REGISTRY, REQUIREMENTS, Level, ModelSpec, Provider, Task
from .providers import completion, parse_message
from .usage_tracker import UsageTracker


class ModelManager:
    def __init__(self, client: httpx.Client | None = None,
                 wait: Callable[[float], None] = sleep) -> None:
        self.client = client
        self.wait = wait
        self.usage = UsageTracker()

    def pick_llm(self, provider: Provider, level: Level, task: Task = "text") -> ModelSpec:
        if provider not in DEFAULTS or level not in LEVELS or task not in REQUIREMENTS:
            raise ValueError("Unknown provider, complexity level or task")
        required = REQUIREMENTS[task]
        image = "image" in required
        kind = "VISION" if image else "TEXT"
        default = DEFAULTS[provider][int(image)]
        if provider == "groq" and level == "low" and not image:
            default = "openai/gpt-oss-20b"
        model = os.getenv(f"{provider.upper()}_{kind}_MODEL", default)
        capabilities = REGISTRY.get((provider, model))
        if capabilities is None or not required <= capabilities:
            raise ModelUnavailable("Model is outside the verified allowlist or lacks the required capability")
        return ModelSpec(provider, model, capabilities, {"low": 1024, "medium": 2048, "high": 4096}[level])

    def candidates(self, task: Task, level: Level):
        if task not in REQUIREMENTS or level not in LEVELS:
            raise ValueError("Unknown task or complexity level")
        for provider in LEVELS[level]:
            try:
                yield self.pick_llm(provider, level, task)
            except ModelUnavailable:
                continue

    def get_model(self, task: Task, level: Level) -> ModelSpec:
        for spec in self.candidates(task, level):
            return spec
        raise ModelUnavailable("No configured model supports this task")

    def invoke_with_fallback(self, messages: list[BaseMessage], task: Task, level: Level,
                             schema: type[BaseModel] | None = None,
                             tools: list[dict] | None = None) -> BaseModel | AIMessage:
        load_dotenv()
        if task not in REQUIREMENTS or level not in LEVELS:
            raise ValueError("Unknown task or complexity level")
        if schema and tools:
            raise ValueError("Use separate calls for structured output and tool calling")
        if any(isinstance(message.content, list) for message in messages):
            if any(not isinstance(block, (str, dict)) or
                   (isinstance(block, dict) and block.get("type") not in {"text", "image_url"})
                   for message in messages if isinstance(message.content, list) for block in message.content):
                raise ValueError("Supported message blocks are text and image_url")
            if any(isinstance(block, dict) and block["type"] == "image_url"
                   for message in messages if isinstance(message.content, list) for block in message.content):
                task = "vision_tools" if tools else "vision_structured" if schema else "vision"
        required = REQUIREMENTS[task]
        if bool(schema) != ("structured" in required) or bool(tools) != ("tools" in required):
            raise ValueError("Task does not match structured output or tool parameters")

        enabled = {name.strip() for name in os.getenv("FREE_TIER_PROVIDERS", "").split(",")}
        client = self.client or httpx.Client(timeout=15, trust_env=False)
        try:
            for spec in self.candidates(task, level):
                key = os.getenv(KEYS[spec.provider])
                if not key or spec.provider not in enabled:
                    continue
                for attempt in range(2):
                    try:
                        raw, usage = completion(client, spec, key, messages, schema, tools)
                        self.usage.record(usage)
                        return parse_message(raw, schema)
                    except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError) as error:
                        delay = retry_delay(error, attempt)
                        if delay is None or attempt == 1:
                            break
                        self.wait(delay)
        finally:
            if self.client is None:
                client.close()
        raise ModelUnavailable("Free-tier providers could not complete this request")


_default = ModelManager()
pick_llm = _default.pick_llm
get_model = _default.get_model
invoke_with_fallback = _default.invoke_with_fallback
