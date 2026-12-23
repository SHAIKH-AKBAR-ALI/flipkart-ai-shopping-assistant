import asyncio
from datetime import timedelta
import json
import os
from pathlib import Path
import sys

V3_ROOT = Path(__file__).resolve().parents[2]


def _server_params(kind):
    from mcp import StdioServerParameters

    environment = {
        key: value for key, value in os.environ.items()
        if key.startswith(("ASTRA_", "HF_", "REDIS_"))
        or key in {"CATALOG_PATH", "SERPAPI_API_KEY", "ORDER_MCP_API_URL", "ORDER_MCP_SESSION_TOKEN"}
    }
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "backend.mcp_server", kind],
        env=environment,
        cwd=str(V3_ROOT),
    )


def _extract_payload(result):
    if result.isError:
        raise ValueError("MCP tool returned an error")
    if isinstance(result.structuredContent, dict):
        return result.structuredContent
    for item in result.content or ():
        text = getattr(item, "text", None)
        if text:
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                return parsed
    raise ValueError("MCP tool returned no structured result")


async def list_tools(kind):
    from mcp import ClientSession
    from mcp.client.stdio import stdio_client

    async with asyncio.timeout(65), stdio_client(_server_params(kind)) as (receive, send):
        async with ClientSession(receive, send, read_timeout_seconds=timedelta(seconds=60)) as session:
            await session.initialize()
            return [tool.name for tool in (await session.list_tools()).tools]


async def call_tool(kind, name, arguments):
    from mcp import ClientSession
    from mcp.client.stdio import stdio_client

    result = None
    async with asyncio.timeout(65), stdio_client(_server_params(kind)) as (receive, send):
        async with ClientSession(receive, send, read_timeout_seconds=timedelta(seconds=60)) as session:
            await session.initialize()
            discovered = {tool.name for tool in (await session.list_tools()).tools}
            if name in discovered:
                result = await session.call_tool(name, arguments)
    if result is None:
        raise ValueError("MCP tool unavailable")
    return _extract_payload(result)


def discover_tools(kind):
    return asyncio.run(list_tools(kind))


def invoke(kind, name, arguments):
    if kind == "product":
        arguments = {"arguments": arguments} if name in {"search_products", "compare_products"} else arguments
    return asyncio.run(call_tool(kind, name, arguments))
