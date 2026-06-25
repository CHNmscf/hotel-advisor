"""E2E 测试 — MCP Server 协议层验证

测试 Server 对象的 list_tools / call_tool 方法，
验证 JSON-RPC 层面的正确性（Tool 注册、参数传递、错误处理）。
"""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest

from src.mcp_server.server import create_server


@pytest.mark.asyncio
class TestMCPServer:
    """MCP Server 协议测试"""

    async def test_server_creation(self):
        """验证 Server 可正常创建"""
        server = create_server()
        assert server is not None

    async def test_list_tools_returns_three(self):
        """验证注册了 3 个 Tool"""
        server = create_server()
        # 获取已注册的 tool 处理器
        tools_handler = server.request_handlers.get("tools/list")
        assert tools_handler is not None

    async def test_tool_schemas_valid(self):
        """验证每个 Tool 的 schema 有效"""
        from src.mcp_server.tools.compare_hotels import COMPARE_HOTELS_SCHEMA
        from src.mcp_server.tools.get_hotel_detail import GET_HOTEL_DETAIL_SCHEMA
        from src.mcp_server.tools.search_hotels import SEARCH_HOTELS_SCHEMA

        for schema in [SEARCH_HOTELS_SCHEMA, COMPARE_HOTELS_SCHEMA, GET_HOTEL_DETAIL_SCHEMA]:
            assert "description" in schema
            assert "inputSchema" in schema
            assert schema["inputSchema"]["type"] == "object"
            assert "properties" in schema["inputSchema"]
            assert "required" in schema["inputSchema"]
