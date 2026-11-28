"""Client for existing local STDIO MCP server. Run from repository root."""
from __future__ import annotations
import os
import sys
from contextlib import asynccontextmanager
from typing import Any
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

@asynccontextmanager
async def local_mcp_session():
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "mcp_server.server"],
        env=dict(os.environ),
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            yield session

async def call_atp(items: list[dict], postal_code: str, requested_delivery_date: str) -> dict[str, Any]:
    async with local_mcp_session() as session:
        result = await session.call_tool(
            "check_fulfillment_feasibility",
            arguments={"items": items, "postal_code": postal_code,
                       "requested_delivery_date": requested_delivery_date},
        )
    if result.isError:
        raise RuntimeError("ATP MCP tool failed; inspect server logs")
    # FastMCP dict return often appears in structuredContent.
    structured = getattr(result, "structuredContent", None)
    if isinstance(structured, dict):
        if "result" in structured and isinstance(structured["result"], dict):
            return structured["result"]
        return structured
    import json
    for part in result.content:
        if getattr(part, "type", None) == "text":
            data = json.loads(part.text)
            if isinstance(data, dict):
                return data
    raise ValueError("Unexpected ATP MCP response")


async def search_products_mcp(size: str, postal_code: str, budget: float | None = None) -> dict[str, Any]:
    """Read-only product lookup through the existing local MCP server."""
    async with local_mcp_session() as session:
        result = await session.call_tool("search_products", arguments={
            "size": size, "postal_code": postal_code, "budget": budget})
    if result.isError:
        raise RuntimeError("Catalog MCP tool failed; inspect server logs")
    structured = getattr(result, "structuredContent", None)
    if isinstance(structured, dict):
        if isinstance(structured.get("result"), dict):
            return structured["result"]
        return structured
    import json
    for part in result.content:
        if getattr(part, "type", None) == "text":
            value = json.loads(part.text)
            if isinstance(value, dict):
                return value.get("result", value)
    raise ValueError("Unexpected catalog MCP response")
