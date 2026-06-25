"""集成测试 — E2E 场景 1：标准推荐全流程

Mock 所有外部依赖（LLM + Search），验证从自然语言输入到 Top 10 推荐的完整链路：
    用户输入 → 意图解析 → 搜索候选 → [价格|评价|视觉] 并行 → 汇总 → Top 10
"""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest

from src.agents.state import AgentState
from src.core.types import SearchStatus


@pytest.mark.asyncio
class TestFullPipeline:
    """端到端场景 1：标准推荐流程"""

    @patch("src.skills.analyze_room_style.AnalyzeRoomStyle._get_vision_llm")
    @patch("src.skills.fetch_room_images.FetchRoomImages._get_search")
    @patch("src.skills.summarize_reviews.SummarizeReviews._get_llm")
    @patch("src.skills.rag_search_reviews.RAGSearchReviews._get_retriever")
    @patch("src.skills.fetch_platform_prices.FetchPlatformPrices._get_llm")
    @patch("src.skills.fetch_platform_prices.FetchPlatformPrices._get_search")
    @patch("src.skills.search_hotels_online.SearchHotelsOnline._get_search")
    @patch("src.skills.search_hotels_online.SearchHotelsOnline._get_llm")
    @patch("src.skills.extract_hotel_info.ExtractHotelInfo._get_llm")
    async def test_standard_recommendation_flow(
        self,
        mock_intent_llm,
        mock_search_llm,
        mock_search_engine,
        mock_price_search,
        mock_price_llm,
        mock_rag_retriever,
        mock_review_llm,
        mock_image_search,
        mock_vision_llm,
    ):
        """完整推荐链路：上海外滩 500 以内现代简约"""
        from src.libs.search.base_search import ImageSearchResult, SearchResult

        # ── Mock 意图解析 ──
        intent_llm = AsyncMock()
        intent_llm.chat.return_value = json.dumps({
            "location": "上海外滩",
            "check_in": "2026-06-01",
            "nights": 1,
            "budget_max": 500,
            "style_preference": "现代简约",
            "scenario": "leisure",
            "extra_requirements": ["含早餐"],
        })
        mock_intent_llm.return_value = intent_llm

        # ── Mock 搜索引擎（候选搜索）──
        search_engine = AsyncMock()
        search_engine.search.return_value = [
            SearchResult(title=f"酒店{i}", link=f"http://ex.com/{i}", snippet=f"酒店{i} 评价不错")
            for i in range(5)
        ]
        mock_search_engine.return_value = search_engine

        # ── Mock 酒店提取 LLM ──
        extract_llm = AsyncMock()
        extract_llm.chat.return_value = json.dumps([
            {"name": "亚朵酒店(外滩店)", "city": "上海", "star": 4, "prices": [{"platform": "ctrip", "room_type": "大床房", "price": 459}]},
            {"name": "全季酒店(外滩店)", "city": "上海", "star": 3, "prices": [{"platform": "meituan", "room_type": "标准间", "price": 299}]},
            {"name": "锦江之星(外滩店)", "city": "上海", "star": 3, "prices": [{"platform": "douyin", "room_type": "大床房", "price": 249}]},
        ])
        mock_search_llm.return_value = extract_llm

        # ── Mock Price Agent ──
        price_search = AsyncMock()
        price_search.search.return_value = [
            SearchResult(title="价格信息", link="http://ex.com/price", snippet="大床房 399"),
        ]
        mock_price_search.return_value = price_search

        price_llm = AsyncMock()
        price_llm.chat.return_value = json.dumps([
            {"platform": "meituan", "room_type": "大床房", "price": 399},
            {"platform": "douyin", "room_type": "大床房", "price": 379},
        ])
        mock_price_llm.return_value = price_llm

        # ── Mock Review Agent ──
        mock_retriever = AsyncMock()
        mock_retriever.query.return_value = [
            {"text": "位置很好，服务态度不错，早餐丰富。", "metadata": {}, "distance": 0.3},
        ]
        mock_rag_retriever.return_value = mock_retriever

        review_llm = AsyncMock()
        review_llm.chat.return_value = json.dumps({
            "overall_score": 82,
            "pros": "位置优越，服务好",
            "cons": "隔音一般",
            "scores": {"service": 85, "hygiene": 80, "location": 90, "facility": 75},
        })
        mock_review_llm.return_value = review_llm

        # ── Mock Visual Agent ──
        image_search = AsyncMock()
        image_search.search_images.return_value = [
            ImageSearchResult(image_url="http://ex.com/room.jpg", title="房间图"),
        ]
        mock_image_search.return_value = image_search

        vision_llm = AsyncMock()
        vision_llm.analyze_image.return_value = json.dumps({
            "style_tags": ["现代简约", "明亮"],
            "cleanliness": 8.0,
            "description": "现代简约风格",
            "highlights": ["落地窗"],
        })
        mock_vision_llm.return_value = vision_llm

        # ── 执行图 ──
        from src.agents.graph import compile_graph

        graph = compile_graph()
        initial_state: AgentState = {
            "raw_text": "上海外滩附近500以内，现代简约风，要有早餐",
            "needs_clarification": False,
            "status": SearchStatus.PENDING,
            "candidates": [],
            "recommendations": [],
            "price_scores": {},
            "review_scores": {},
            "visual_scores": {},
        }

        result = await graph.ainvoke(initial_state)

        # ── 验证 ──
        assert result["status"] == SearchStatus.COMPLETED
        assert result["needs_clarification"] is False
        assert len(result["candidates"]) >= 1
        assert len(result["recommendations"]) >= 1

        # 推荐应有排名和评分
        top1 = result["recommendations"][0]
        assert top1.rank == 1
        assert top1.score.final_score > 0
        assert top1.score.price_score >= 0
        assert top1.score.review_score >= 0
        assert top1.score.visual_score >= 0
