"""MCP Server 入口 — Stdio Transport

通过 Python MCP SDK 暴露酒店推荐能力，
支持 search_hotels / compare_hotels / get_hotel_detail 三个 Tool。

启动方式：python -m src.mcp_server.server
"""

from __future__ import annotations

import asyncio
import logging

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from src.core.settings import get_settings
from src.mcp_server.tools.compare_hotels import (
    COMPARE_HOTELS_SCHEMA,
    handle_compare_hotels,
)
from src.mcp_server.tools.get_hotel_detail import (
    GET_HOTEL_DETAIL_SCHEMA,
    handle_get_hotel_detail,
)
from src.mcp_server.tools.search_hotels import (
    SEARCH_HOTELS_SCHEMA,
    handle_search_hotels,
)

logger = logging.getLogger(__name__)

# ── Tool 注册表 ──
_TOOLS: dict[str, dict] = {
    "search_hotels": {
        "schema": SEARCH_HOTELS_SCHEMA,
        "handler": handle_search_hotels,
    },
    "compare_hotels": {
        "schema": COMPARE_HOTELS_SCHEMA,
        "handler": handle_compare_hotels,
    },
    "get_hotel_detail": {
        "schema": GET_HOTEL_DETAIL_SCHEMA,
        "handler": handle_get_hotel_detail,
    },
}


def create_server() -> Server:
    """创建并配置 MCP Server 实例"""
    settings = get_settings()
    server = Server(settings.mcp.server_name)

    @server.list_tools()
    async def list_tools() -> list[Tool]:
        """列出所有可用 Tool"""
        tools = []
        for name, entry in _TOOLS.items():
            schema = entry["schema"]
            tools.append(
                Tool(
                    name=name,
                    description=schema["description"],
                    inputSchema=schema["inputSchema"],
                )
            )
        return tools
    server.request_handlers.setdefault("tools/list", list_tools)

    @server.call_tool()
    async def call_tool(name: str, arguments: dict) -> list[TextContent]:
        """调用指定 Tool"""
        if name not in _TOOLS:
            return [TextContent(type="text", text=f"Unknown tool: {name}")]

        handler = _TOOLS[name]["handler"]
        try:
            result = await handler(arguments)
            return [TextContent(type="text", text=result)]
        except Exception as e:
            logger.exception("Tool '%s' execution failed", name)
            return [TextContent(type="text", text=f"Error: {e}")]
    server.request_handlers.setdefault("tools/call", call_tool)

    return server


async def run_server() -> None:
    """以 Stdio Transport 运行 MCP Server"""
    server = create_server()
    logger.info("Starting MCP Server '%s' with Stdio Transport", get_settings().mcp.server_name)

    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main() -> None:
    """入口函数"""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    asyncio.run(run_server())


if __name__ == "__main__":
    main()
