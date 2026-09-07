"""单元测试 — 酒店搜索 Skill (src/skills/search_hotels_online.py)

使用 Mock Search + Mock LLM 隔离外部依赖。
"""

from __future__ import annotations

import json

import pytest

from src.core.types import ParsedIntent, TravelScenario
from src.libs.llm.base_llm import BaseLLM
from src.libs.search.base_search import BaseSearch, ImageSearchResult, SearchResult
from src.skills.search_hotels_online import SearchHotelsOnline


class MockSearch(BaseSearch):
    """Mock 搜索引擎"""

    def __init__(self, results: list[SearchResult] | None = None) -> None:
        self._results = results if results is not None else [
            SearchResult(
                title="上海外滩亚朵酒店 - 携程",
                link="https://ctrip.com/hotel/123",
                snippet="大床房 ¥459起，含早，近地铁2号线",
            ),
            SearchResult(
                title="全季酒店(上海外滩店) - 美团",
                link="https://meituan.com/hotel/456",
                snippet="标准间 ¥299起，地铁口旁边",
            ),
        ]

    async def search(self, query, *, num_results=10, location=None) -> list[SearchResult]:
        return self._results[:num_results]

    async def search_images(self, query, *, num_results=10) -> list[ImageSearchResult]:
        return []


class MockLLM(BaseLLM):
    """Mock LLM — 返回结构化酒店 JSON"""

    def __init__(self, hotels_data: list[dict] | None = None) -> None:
        self._data = hotels_data or [
            {
                "name": "上海外滩亚朵酒店",
                "address": "上海市黄浦区中山东一路XX号",
                "city": "上海",
                "brand": "亚朵",
                "star": 4,
                "rating": 4.7,
                "prices": [
                    {"platform": "ctrip", "room_type": "大床房", "price": 459},
                ],
                "tags": ["近地铁", "含早餐"],
            },
            {
                "name": "全季酒店(上海外滩店)",
                "address": "上海市黄浦区四川中路XX号",
                "city": "上海",
                "brand": "全季",
                "star": 3,
                "rating": 4.3,
                "prices": [
                    {"platform": "meituan", "room_type": "标准间", "price": 299},
                ],
                "tags": ["近地铁", "经济实惠"],
            },
        ]

    async def chat(self, messages, *, model=None, temperature=None, max_tokens=None) -> str:
        return json.dumps(self._data, ensure_ascii=False)

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [[0.0] * 10 for _ in texts]


class TestSearchHotelsOnline:
    """酒店搜索 Skill 测试"""

    @pytest.mark.asyncio
    async def test_basic_search(self):
        """测试基本搜索流程"""
        intent = ParsedIntent(location="上海外滩", budget_max=500)
        skill = SearchHotelsOnline(search_engine=MockSearch(), llm=MockLLM())
        hotels = await skill.execute(intent=intent)

        assert len(hotels) == 2
        assert hotels[0].name == "上海外滩亚朵酒店"
        assert hotels[0].city == "上海"
        assert hotels[0].prices == []

    @pytest.mark.asyncio
    async def test_max_candidates_limit(self):
        """测试候选数量限制"""
        intent = ParsedIntent(location="上海")
        many_hotels = [{"name": f"Hotel {i}", "city": "上海"} for i in range(50)]
        skill = SearchHotelsOnline(search_engine=MockSearch(), llm=MockLLM(many_hotels))
        hotels = await skill.execute(intent=intent, max_candidates=10)

        assert len(hotels) <= 10

    @pytest.mark.asyncio
    async def test_empty_search_results(self):
        """测试搜索无结果"""
        intent = ParsedIntent(location="某个非常偏僻的地方")
        skill = SearchHotelsOnline(search_engine=MockSearch(results=[]), llm=MockLLM())
        hotels = await skill.execute(intent=intent)

        assert hotels == []

    @pytest.mark.asyncio
    async def test_malformed_llm_response(self):
        """测试 LLM 返回无法解析的内容"""
        intent = ParsedIntent(location="上海")

        class BadLLM(BaseLLM):
            async def chat(self, messages, **kwargs) -> str:
                return "这不是JSON"
            async def embed(self, texts):
                return []

        skill = SearchHotelsOnline(search_engine=MockSearch(), llm=BadLLM())
        hotels = await skill.execute(intent=intent)

        assert hotels == []

    @pytest.mark.asyncio
    async def test_query_includes_budget(self):
        """测试搜索关键词包含预算"""
        intent = ParsedIntent(
            location="杭州西湖",
            budget_max=600,
            style_preference="现代简约",
            extra_requirements=["含早餐"],
        )
        skill = SearchHotelsOnline(search_engine=MockSearch(), llm=MockLLM())
        query = skill._build_search_query(intent)

        assert "杭州西湖" in query
        assert "酒店" in query
        assert "600" in query
        assert "现代简约" in query

    def test_rating_is_normalized(self):
        skill = SearchHotelsOnline(search_engine=MockSearch(), llm=MockLLM())
        hotels = skill._parse_hotels(json.dumps([
            {"name": "高分酒店", "city": "上海", "rating": 9.2},
            {"name": "百分酒店", "city": "上海", "rating": 92},
            {"name": "坏分酒店", "city": "上海", "rating": 101},
        ]))

        assert hotels[0].rating == 4.6
        assert hotels[1].rating == 4.6
        assert hotels[2].rating is None
