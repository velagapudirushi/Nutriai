from typing import Any

import httpx
from langchain_core.messages import AIMessage, BaseMessage
from pydantic import BaseModel

from .model_registry import ModelSpec
from .usage_tracker import Usage

BASES = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "groq": "https://api.groq.com/openai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
}
ROLES = {"human": "user", "system": "system", "ai": "assistant", "tool": "tool"}


def to_wire(message: BaseMessage) -> dict[str, Any]:
    result = {"role": ROLES[message.type], "content": message.content}
    if isinstance(message, AIMessage) and message.additional_kwargs.get("tool_calls"):
        result["tool_calls"] = message.additional_kwargs["tool_calls"]
        if not message.content:
            result["content"] = None
    if message.type == "tool":
        result["tool_call_id"] = message.tool_call_id
    return result


def completion(client: httpx.Client, spec: ModelSpec, key: str,
               messages: list[BaseMessage], schema: type[BaseModel] | None,
               tools: list[dict] | None) -> tuple[dict, Usage]:
    body = {
        "model": spec.model,
        "messages": [to_wire(message) for message in messages],
        "max_tokens": spec.max_tokens,
    }
    if spec.provider == "openrouter":
        body["provider"] = {
            "require_parameters": True,
            "max_price": {"prompt": 0, "completion": 0, "request": 0, "image": 0},
        }
    if schema:
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema()},
        }
    if tools:
        body["tools"] = tools
    response = client.post(f"{BASES[spec.provider]}/chat/completions",
                           headers={"Authorization": f"Bearer {key}"}, json=body)
    response.raise_for_status()
    data = response.json()
    usage = data.get("usage") or {}
    return data["choices"][0]["message"], Usage(
        spec.provider, spec.model, usage.get("prompt_tokens") or 0,
        usage.get("completion_tokens") or 0,
    )


def parse_message(message: dict, schema: type[BaseModel] | None) -> BaseModel | AIMessage:
    if schema:
        return schema.model_validate_json(message["content"])
    if not message.get("content") and not message.get("tool_calls"):
        raise ValueError("Provider returned an empty response")
    return AIMessage(content=message.get("content") or "",
                     additional_kwargs={"tool_calls": message.get("tool_calls") or []})
