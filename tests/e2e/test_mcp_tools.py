"""E2E 测试 — MCP Tools 端到端验证

直接调用 MCP Tool handler（绕过 Stdio Transport），
验证从输入到结构化 JSON 输出的完整链路。
"""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest


@pytest.mark.asyncio
class TestSearchHotelsTool:
    """search_hotels MCP Tool 测试"""

    @patch("src.mcp_server.tools.search_hotels.get_graph")
    async def test_search_returns_recommendations(self, mock_get_graph):
        """正常搜索返回推荐"""
        from src.core.types import Hotel, HotelPrice, Platform, Recommendation, Score, SearchStatus

        mock_graph = AsyncMock()
        mock_graph.ainvoke.return_value = {
            "needs_clarification": False,
            "status": SearchStatus.COMPLETED,
            "candidates": [
                Hotel(
                    id="h1", name="测试酒店", city="上海",
                    prices=[HotelPrice(platform=Platform.CTRIP, room_type="大床房", price=450)],
                    tags=["近地铁"],
                ),
            ],
            "recommendations": [
                Recommendation(
                    rank=1,
                    hotel=Hotel(
                        id="h1", name="测试酒店", city="上海",
                        prices=[HotelPrice(platform=Platform.CTRIP, room_type="大床房", price=450)],
                        tags=["近地铁"],
                    ),
                    score=Score(hotel_id="h1", price_score=85, review_score=78, visual_score=72),
                    reason="性价比高",
                ),
            ],
        }
        mock_get_graph.return_value = mock_graph

        from src.mcp_server.tools.search_hotels import handle_search_hotels

        result_str = await handle_search_hotels({"query": "上海外滩500以内"})
        result = json.loads(result_str)

        assert result["status"] == "completed"
        assert len(result["recommendations"]) == 1
        assert result["recommendations"][0]["hotel"]["name"] == "测试酒店"
        assert result["recommendations"][0]["score"]["price"] == 85

    @patch("src.mcp_server.tools.search_hotels.get_graph")
    async def test_search_clarification(self, mock_get_graph):
        """模糊输入返回追问"""
        from src.core.types import ClarifyQuestion, SearchStatus

        mock_graph = AsyncMock()
        mock_graph.ainvoke.return_value = {
            "needs_clarification": True,
            "status": SearchStatus.CLARIFYING,
            "clarify_question": ClarifyQuestion(
                question="请问想去哪个城市？",
                missing_fields=["location"],
            ),
            "candidates": [],
        }
        mock_get_graph.return_value = mock_graph

        from src.mcp_server.tools.search_hotels import handle_search_hotels

        result_str = await handle_search_hotels({"query": "帮我找个好酒店"})
        result = json.loads(result_str)

        assert result["status"] == "clarifying"
        assert "城市" in result["question"]

    async def test_empty_query_returns_error(self):
        from src.mcp_server.tools.search_hotels import handle_search_hotels

        result_str = await handle_search_hotels({"query": ""})
        result = json.loads(result_str)
        assert "error" in result


@pytest.mark.asyncio
class TestCompareHotelsTool:
    """compare_hotels MCP Tool 测试"""

    async def test_compare_two_hotels(self):
        from src.mcp_server.tools.compare_hotels import handle_compare_hotels

        result_str = await handle_compare_hotels({
            "hotels": [
                {"name": "亚朵酒店", "city": "上海", "star": 4, "rating": 4.5,
                 "prices": [{"platform": "ctrip", "room_type": "大床房", "price": 450}]},
                {"name": "全季酒店", "city": "上海", "star": 3, "rating": 4.2,
                 "prices": [{"platform": "meituan", "room_type": "标准间", "price": 280}]},
            ],
            "scenario": "leisure",
        })
        result = json.loads(result_str)

        assert "comparison" in result
        assert len(result["comparison"]) == 2
        assert "highlights" in result
        assert result["highlights"]["best_overall"]
        assert result["scenario"] == "leisure"

    async def test_compare_insufficient_hotels(self):
        from src.mcp_server.tools.compare_hotels import handle_compare_hotels

        result_str = await handle_compare_hotels({"hotels": [{"name": "只有一家"}]})
        result = json.loads(result_str)
        assert "error" in result

    async def test_budget_scenario(self):
        """穷游场景下便宜酒店排名更高"""
        from src.mcp_server.tools.compare_hotels import handle_compare_hotels

        result_str = await handle_compare_hotels({
            "hotels": [
                {"name": "贵酒店", "star": 5, "rating": 4.9,
                 "prices": [{"platform": "ctrip", "price": 1200}]},
                {"name": "便宜酒店", "star": 3, "rating": 4.0,
                 "prices": [{"platform": "meituan", "price": 180}]},
            ],
            "scenario": "budget",
            "budget_max": 300,
        })
        result = json.loads(result_str)

        # 穷游场景 best_price 应该是便宜酒店
        assert result["highlights"]["best_price"] == "便宜酒店"


@pytest.mark.asyncio
class TestGetHotelDetailTool:
    """get_hotel_detail MCP Tool 测试"""

    @patch("src.mcp_server.tools.get_hotel_detail.FetchPlatformPrices")
    async def test_get_detail_with_prices(self, MockFetch):
        """获取酒店详情含价格"""
        from src.core.types import Hotel, HotelPrice, Platform

        mock_skill = AsyncMock()
        mock_skill.execute.return_value = [
            Hotel(
                id="detail_query",
                name="亚朵酒店(外滩店)",
                city="上海",
                prices=[
                    HotelPrice(platform=Platform.CTRIP, room_type="大床房", price=459),
                    HotelPrice(platform=Platform.MEITUAN, room_type="大床房", price=439),
                    HotelPrice(platform=Platform.DOUYIN, room_type="大床房", price=399),
                ],
            )
        ]
        MockFetch.return_value = mock_skill

        from src.mcp_server.tools.get_hotel_detail import handle_get_hotel_detail

        result_str = await handle_get_hotel_detail({
            "check_in": "2026-06-01",
            "check_out": "2026-06-02",
            "hotel_name": "亚朵酒店(外滩店)",
            "city": "上海",
        })
        result = json.loads(result_str)

        assert result["hotel"]["name"] == "亚朵酒店(外滩店)"
        assert len(result["prices"]) == 3
        assert result["price_summary"]["platform_count"] == 3
        assert result["price_summary"]["min_price"] == 399
        assert result["price_summary"]["max_saving"] == 60  # 459 - 399

    async def test_empty_hotel_name(self):
        from src.mcp_server.tools.get_hotel_detail import handle_get_hotel_detail

        result_str = await handle_get_hotel_detail({"hotel_name": ""})
        result = json.loads(result_str)
        assert "error" in result
