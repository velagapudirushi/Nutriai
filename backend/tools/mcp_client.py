import asyncio
import json
import sys
from collections.abc import Sequence
from typing import Protocol

from langchain_core.messages import ToolMessage
from langchain_mcp_adapters.client import MultiServerMCPClient
from pydantic import create_model

from backend.schemas.food import Name, Schema

ARGUMENTS = {
    "grocery_search": {"query": (Name, ...)},
    "grocery_detail": {"sku": (Name, ...)},
    "restaurant_search": {"location": (Name, ...)},
    "restaurant_menu": {"restaurant": (Name, ...), "location": (Name, ...)},
    "restaurant_detail": {"sku": (Name, ...)},
}
SCHEMAS = {name: create_model(name, __base__=Schema, **fields) for name, fields in ARGUMENTS.items()}


class CommerceTools(Protocol):
    async def call(self, name: str, **arguments: str) -> object: ...
    async def parallel(self, calls: Sequence[tuple[str, dict[str, str]]]) -> list[object]: ...


class ToolUnavailable(RuntimeError):
    pass


class MockMCP:
    def __init__(self, allowed_tools: frozenset[str] = frozenset(SCHEMAS)) -> None:
        self.allowed_tools = allowed_tools
        self.client = MultiServerMCPClient({
            server: {"transport": "stdio", "command": sys.executable,
                     "args": ["-m", f"backend.mock_mcp.{module}"], "env": {}}
            for server, module in {"grocery": "grocery_server", "restaurant": "food_server"}.items()
        })
        self._tools = {}

    async def call(self, name: str, **arguments: str) -> object:
        if name not in self.allowed_tools or name not in SCHEMAS:
            raise PermissionError("MCP tool is outside the permitted catalog")
        validated = SCHEMAS[name].model_validate(arguments).model_dump()
        for _ in range(2):
            try:
                async with asyncio.timeout(8):
                    if name not in self._tools:
                        server = name.partition("_")[0]
                        tools = await self.client.get_tools(server_name=server)
                        self._tools.update({tool.name: tool for tool in tools if tool.name in self.allowed_tools})
                    result = await self._tools[name].ainvoke({
                        "name": name, "args": validated, "id": "catalog", "type": "tool_call",
                    })
                    if not isinstance(result, ToolMessage) or result.status == "error":
                        raise ToolUnavailable("MCP tool returned an error")
                    artifact = result.artifact or {}
                    if "structured_content" in artifact:
                        payload = artifact["structured_content"]
                        if set(payload) == {"result"}:
                            return payload["result"]
                        return payload
                    return self._decode_content(result.content)
            except Exception:
                # A fresh read can recover from transient session errors. Never retry writes here.
                continue
        raise ToolUnavailable(f"Simulated catalog tool failed: {name}")

    @staticmethod
    def _decode_content(content: str | list) -> object:
        if isinstance(content, str):
            return json.loads(content)
        return [json.loads(block["text"]) for block in content]

    async def parallel(self, calls: Sequence[tuple[str, dict[str, str]]]) -> list[object]:
        return await _parallel(self, calls)


class CommerceRouter:
    """Route the read-only MCP contracts to independently replaceable providers."""

    def __init__(self, *, grocery: CommerceTools, restaurant: CommerceTools) -> None:
        self._providers = {"grocery": grocery, "restaurant": restaurant}

    async def call(self, name: str, **arguments: str) -> object:
        if name not in SCHEMAS:
            raise PermissionError("Commerce tool is outside the permitted catalog")
        validated = SCHEMAS[name].model_validate(arguments).model_dump()
        return await self._providers[name.partition("_")[0]].call(name, **validated)

    async def parallel(self, calls: Sequence[tuple[str, dict[str, str]]]) -> list[object]:
        return await _parallel(self, calls)


async def _parallel(tools: CommerceTools, calls: Sequence[tuple[str, dict[str, str]]]) -> list[object]:
    semaphore = asyncio.Semaphore(4)

    async def invoke(name: str, arguments: dict[str, str]) -> object:
        async with semaphore:
            return await tools.call(name, **arguments)

    results = await asyncio.gather(*(invoke(name, arguments) for name, arguments in calls),
                                   return_exceptions=True)
    for result in results:
        if isinstance(result, BaseException):
            raise result
    return results
