import asyncio
import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Protocol

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import McpError
from mcp.types import CallToolResult
from pydantic import AwareDatetime, HttpUrl, TypeAdapter, ValidationError

from backend.schemas.discovery import Coordinates
from backend.schemas.restaurant_catalog import (
    CatalogArea, CatalogDishQuery, CatalogRestaurantQuery, CatalogResult, CatalogStatus,
    RecordedDish, RecordedMenu, RecordedMenuItem, RecordedRestaurant, RestaurantId,
)
from backend.tools.commerce_links import commerce_links

ENDPOINT = "https://indiarestros.com/mcp"
READ_TOOLS = frozenset({"search_restaurants", "search_dishes", "get_restaurant", "get_menu"})


class RestaurantCatalogProvider(Protocol):
    async def search_restaurants(self, query: CatalogRestaurantQuery) -> CatalogResult[list[RecordedRestaurant]]: ...
    async def search_dishes(self, query: CatalogDishQuery) -> CatalogResult[list[RecordedDish]]: ...
    async def get_restaurant(self, restaurant_id: RestaurantId) -> CatalogResult[RecordedRestaurant]: ...
    async def get_menu(self, restaurant_id: RestaurantId) -> CatalogResult[RecordedMenu]: ...


def _result[T](status: CatalogStatus, data: T | None = None) -> CatalogResult[T]:
    return CatalogResult(status=status, data=data, retrieved_at=datetime.now(UTC),
                         ordering_links=commerce_links("restaurant"))


def _location_args(query: CatalogArea) -> dict:
    args = query.model_dump(include={"city", "locality", "limit"}, exclude_none=True)
    if query.center:
        args.update(lat=query.center.latitude, lon=query.center.longitude, radius_m=query.radius_m or 3000)
    return args


def _price(value: object, currency: str | None = "INR") -> int | None:
    if value is None or currency != "INR":
        return None
    try:
        paise = Decimal(str(value)) * 100
        if paise.is_finite() and 0 <= paise <= 10_000_000 and paise == paise.to_integral_value():
            return int(paise)
    except InvalidOperation:
        pass
    return None


def _updated(value: object) -> datetime | None:
    try:
        return TypeAdapter(AwareDatetime).validate_python(value) if isinstance(value, str) else None
    except ValidationError:
        return None


def _https(value: object) -> HttpUrl | None:
    if not isinstance(value, str):
        return None
    if value.startswith("/r/"):
        value = "https://indiarestros.com" + value
    try:
        url = HttpUrl(value)
        return url if url.scheme == "https" and not url.username and not url.password else None
    except ValidationError:
        return None


def _record_ordering_links(result: CatalogResult, urls: list[object]) -> None:
    for link in result.ordering_links:
        hosts = ({"zomato.com", "www.zomato.com"} if link.provider == "zomato"
                 else {"swiggy.com", "www.swiggy.com"})
        for value in urls:
            url = _https(value)
            # Keep only provider storefront or listing URLs reported by the catalog.
            if url and url.host in hosts and url.port in (None, 443) and url.path != "/":
                link.url = url
                break


def _restaurant(row: dict) -> RecordedRestaurant:
    lat, lon = row.get("lat"), row.get("lon")
    geo = row.get("geo")
    if isinstance(geo, dict) and geo.get("type") == "Point":
        point = geo.get("coordinates")
        if isinstance(point, list) and len(point) == 2:
            lon, lat = point
    address = row.get("address")
    detail = address if isinstance(address, dict) else {}
    try:
        coordinates = Coordinates(latitude=lat, longitude=lon) if lat is not None and lon is not None else None
    except ValidationError:
        coordinates = None
    return RecordedRestaurant(
        restaurant_id=row.get("id"), name=row.get("name"), city=detail.get("city") or row.get("city"),
        locality=detail.get("locality") or row.get("locality"),
        address=detail.get("street") if detail else address if isinstance(address, str) else None,
        cuisines=row.get("cuisines") or [], coordinates=coordinates,
        source_url=_https(row.get("url") or row.get("path")), record_updated_at=_updated(row.get("updated")),
    )


def _menu_fields(row: dict, section: str | None, currency: str | None = "INR") -> dict:
    return {
        "name": row.get("name"), "section": section, "description": row.get("desc"),
        "recorded_price_paise": _price(row.get("price"), currency),
        "vegetarian": row.get("veg") if isinstance(row.get("veg"), bool) else None,
    }


def _dish(row: dict) -> RecordedDish:
    return RecordedDish(
        **_menu_fields(row, row.get("section"), row.get("currency", "INR")),
        dish_id=row.get("id"), restaurant_id=row.get("rid"), restaurant_name=row.get("r_name"),
        restaurant_url=_https(row.get("restaurant_url") or row.get("r_path")),
        city=row.get("city"), locality=row.get("locality"), menu_updated_at=_updated(row.get("updated")),
    )


def _decode(reply: CallToolResult) -> dict:
    if reply.isError:
        raise ValueError("MCP tool rejected the read")
    if reply.structuredContent is not None:
        return reply.structuredContent
    parts = reply.content
    if len(parts) == 1 and parts[0].type == "text":
        parsed = json.loads(parts[0].text)
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("Unexpected MCP tool result")


def _rate_limited(error: BaseException) -> bool:
    if isinstance(error, BaseExceptionGroup):
        return any(_rate_limited(item) for item in error.exceptions)
    if isinstance(error, httpx.HTTPStatusError):
        return error.response.status_code == 429
    return isinstance(error, McpError) and "rate limit" in error.error.message.casefold()


class IndiaRestros:
    @asynccontextmanager
    async def _session(self) -> AsyncIterator[ClientSession]:
        async with asyncio.timeout(12), httpx.AsyncClient(timeout=8, trust_env=False) as http:
            async with streamable_http_client(ENDPOINT, http_client=http) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    yield session

    async def _read(self, name: str, arguments: dict) -> tuple[CatalogStatus, dict]:
        if name not in READ_TOOLS:
            raise PermissionError("IndiaRestros tool is outside the read-only allowlist")
        try:
            async with self._session() as session:
                tools = await session.list_tools()
                tool = next((tool for tool in tools.tools if tool.name == name), None)
                if not tool or not tool.annotations or tool.annotations.readOnlyHint is not True:
                    return "unavailable", {}
                if arguments.keys() - tool.inputSchema.get("properties", {}).keys():
                    return "unavailable", {}
                payload = _decode(await session.call_tool(name, arguments))
        except Exception as error:
            return ("rate_limited" if _rate_limited(error) else "unavailable"), {}
        if "error" in payload:
            return ("not_found" if payload["error"] == "not_found" else "unavailable"), {}
        return "ok", payload

    async def _search[T](self, tool: str, args: dict, parser: Callable[[dict], T], limit: int) -> CatalogResult[list[T]]:
        status, payload = await self._read(tool, args)
        if status != "ok":
            return _result(status)
        rows = payload.get("results")
        if not isinstance(rows, list):
            return _result("unavailable")
        parsed = []
        for row in rows[:limit]:
            if isinstance(row, dict):
                try:
                    parsed.append(parser(row))
                except ValidationError:
                    continue
        return _result("ok", parsed) if parsed or not rows else _result("unavailable")

    async def search_restaurants(self, query: CatalogRestaurantQuery) -> CatalogResult[list[RecordedRestaurant]]:
        args = _location_args(query)
        args.update(query.model_dump(include={"cuisine"}, exclude_none=True))
        if query.query:
            args["q"] = query.query
        return await self._search("search_restaurants", args, _restaurant, query.limit)

    async def search_dishes(self, query: CatalogDishQuery) -> CatalogResult[list[RecordedDish]]:
        args = {**_location_args(query), "q": query.dish}
        if query.vegetarian is not None:
            args["veg"] = query.vegetarian
        if query.max_price_paise is not None and query.max_price_paise >= 100:
            args["max_price"] = (query.max_price_paise + 99) // 100
        result = await self._search("search_dishes", args, _dish, query.limit)
        if result.data is not None and query.max_price_paise is not None:
            result.data = [dish for dish in result.data if dish.recorded_price_paise is not None
                           and dish.recorded_price_paise <= query.max_price_paise]
        return result

    async def get_restaurant(self, restaurant_id: RestaurantId) -> CatalogResult[RecordedRestaurant]:
        rid = TypeAdapter(RestaurantId).validate_python(restaurant_id)
        status, row = await self._read("get_restaurant", {"id": rid})
        if status != "ok":
            return _result(status)
        try:
            data = _restaurant(row)
            if data.restaurant_id.removeprefix("IRR-") != rid.removeprefix("IRR-"):
                return _result("unavailable")
        except ValidationError:
            return _result("unavailable")
        result = _result("ok", data)
        sources = row.get("sources")
        if isinstance(sources, list):
            _record_ordering_links(result, [item.get("url") for item in sources if isinstance(item, dict)])
        return result

    async def get_menu(self, restaurant_id: RestaurantId) -> CatalogResult[RecordedMenu]:
        rid = TypeAdapter(RestaurantId).validate_python(restaurant_id)
        status, row = await self._read("get_menu", {"id": rid})
        if status != "ok":
            return _result(status)
        actual_id = row.get("restaurant")
        if not isinstance(actual_id, str) or actual_id.removeprefix("IRR-") != rid.removeprefix("IRR-"):
            return _result("unavailable")
        if "menu" in row and row["menu"] is None:
            return _result("missing_menu")
        sections = row.get("sections")
        if not isinstance(sections, list):
            return _result("unavailable")
        items = []
        for section in sections:
            if not isinstance(section, dict) or not isinstance(section.get("items"), list):
                continue
            for item in section["items"]:
                if isinstance(item, dict):
                    try:
                        items.append(RecordedMenuItem(**_menu_fields(item, section.get("name"))))
                    except ValidationError:
                        continue
        try:
            data = RecordedMenu(
                restaurant_id=actual_id, restaurant_name=row.get("name"), items=items,
                source_url=_https(row.get("url")), upstream_source=row.get("source"),
                upstream_url=_https(row.get("source_url")), menu_updated_at=_updated(row.get("updated")),
            )
        except ValidationError:
            return _result("unavailable")
        result = _result("ok", data)
        _record_ordering_links(result, [row.get("source_url")])
        return result
