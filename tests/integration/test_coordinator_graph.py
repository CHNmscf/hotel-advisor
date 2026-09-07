"""集成测试 — Coordinator Agent + LangGraph 图

验证 parse_intent → search_candidates 的完整链路，
使用 Mock LLM + Mock Search 隔离外部依赖。
"""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest

from src.agents.state import AgentState
from src.core.types import SearchStatus


@pytest.mark.asyncio
class TestCoordinatorGraph:
    """Coordinator 图集成测试"""

    @patch("src.skills.search_hotels_online.SearchHotelsOnline._get_search")
    @patch("src.skills.search_hotels_online.SearchHotelsOnline._get_llm")
    @patch("src.skills.extract_hotel_info.ExtractHotelInfo._get_llm")
    async def test_complete_flow(self, mock_intent_llm, mock_search_llm, mock_search_engine):
        """测试意图解析 → 候选搜索完整链路"""
        from src.libs.search.base_search import SearchResult

        # Mock 意图解析 LLM
        intent_llm = AsyncMock()
        intent_llm.chat.return_value = json.dumps({
            "location": "南昌八一广场",
            "check_in": "2026-06-01",
            "nights": 1,
            "budget_max": 500,
            "scenario": "leisure",
        })
        mock_intent_llm.return_value = intent_llm

        # Mock 搜索引擎
        search_engine = AsyncMock()
        search_engine.search.return_value = [
            SearchResult(title="南昌八一广场亚朵酒店", link="http://example.com", snippet="公开酒店资料"),
        ]
        mock_search_engine.return_value = search_engine

        # Mock 酒店提取 LLM
        extract_llm = AsyncMock()
        extract_llm.chat.return_value = json.dumps([
            {"name": "南昌八一广场亚朵酒店", "city": "南昌", "star": 4, "source_url": "http://example.com"},
        ])
        mock_search_llm.return_value = extract_llm

        # 执行图
        from src.agents.graph import compile_graph

        graph = compile_graph()
        initial_state: AgentState = {
            "raw_text": "南昌八一广场附近",
            "needs_clarification": False,
            "status": SearchStatus.PENDING,
            "candidates": [],
            "recommendations": [],
        }

        result = await graph.ainvoke(initial_state)

        assert result["needs_clarification"] is False
        assert result["status"] == SearchStatus.COMPLETED
        assert len(result["candidates"]) == 1
        assert result["candidates"][0].name == "南昌八一广场亚朵酒店"
        assert result["recommendations"] == []

    @patch("src.skills.extract_hotel_info.ExtractHotelInfo._get_llm")
    async def test_clarification_flow(self, mock_intent_llm):
        """测试模糊输入触发追问后图终止"""
        intent_llm = AsyncMock()
        intent_llm.chat.return_value = json.dumps({
            "needs_clarification": True,
            "missing_fields": ["location"],
            "clarify_question": "请问想去哪个城市？",
        })
        mock_intent_llm.return_value = intent_llm

        from src.agents.graph import compile_graph

        graph = compile_graph()
        initial_state: AgentState = {
            "raw_text": "帮我找个好酒店",
            "needs_clarification": False,
            "status": SearchStatus.PENDING,
            "candidates": [],
            "recommendations": [],
        }

        result = await graph.ainvoke(initial_state)

        assert result["needs_clarification"] is True
        assert result["status"] == SearchStatus.CLARIFYING
        # 不应执行搜索
        assert result.get("candidates", []) == []
