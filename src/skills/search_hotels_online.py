"""酒店搜索 Skill — 搜索引擎查酒店候选列表

通过 SerpAPI 搜索酒店信息，再用 Qwen3-Max 从搜索结果中
提取结构化酒店数据（名称、地址、评分、图片 URL）。
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any

from src.core.types import Hotel, ParsedIntent
from src.libs.llm.base_llm import BaseLLM
from src.libs.search.base_search import BaseSearch
from src.skills.base_skill import BaseSkill, register_skill

logger = logging.getLogger(__name__)

_EXTRACTION_PROMPT = """你是一个酒店信息提取专家。请从以下搜索结果中提取酒店信息。

对于每个酒店，提取：
1. name: 酒店名称
2. address: 地址
3. city: 城市
4. brand: 品牌（如有）
5. star: 星级 1-5（如有）
6. rating: 评分 0-5（如有）
7. image_urls: 图片 URL 列表（如有）
8. tags: 特征标签列表（如"近地铁"、"含早"等）

请以 JSON 数组格式返回。去重：同一酒店（名称相似 + 同城市）合并为一条。
候选搜索阶段不得提取或输出 prices。

搜索结果：
{search_results}
"""


@register_skill("search_hotels_online")
class SearchHotelsOnline(BaseSkill):
    """酒店搜索 Skill：搜索引擎查酒店 → LLM 提取结构化信息"""

    def __init__(
        self,
        search_engine: BaseSearch | None = None,
        llm: BaseLLM | None = None,
    ) -> None:
        self._search = search_engine
        self._llm = llm

    @property
    def name(self) -> str:
        return "search_hotels_online"

    @property
    def description(self) -> str:
        return "通过搜索引擎获取酒店候选列表，并用 LLM 提取结构化信息"

    def _get_search(self) -> BaseSearch:
        if self._search is None:
            from src.libs.search import get_search
            self._search = get_search()
        return self._search

    def _get_llm(self) -> BaseLLM:
        if self._llm is None:
            from src.libs.llm.qwen_llm import QwenLLM
            self._llm = QwenLLM()
        return self._llm

    async def execute(
        self,
        *,
        intent: ParsedIntent,
        max_candidates: int = 30,
        **kwargs: Any,
    ) -> list[Hotel]:
        """执行酒店搜索

        Args:
            intent: 解析后的用户意图
            max_candidates: 最大候选数量

        Returns:
            结构化的 Hotel 列表
        """
        # 1. 构建搜索查询
        query = self._build_search_query(intent)
        logger.info("Searching hotels with query: %s", query)

        # 2. 执行搜索
        search_engine = self._get_search()
        results = await search_engine.search(
            query,
            num_results=max_candidates,
            location=intent.location,
        )

        if not results:
            logger.warning("No search results for query: %s", query)
            return []

        # 3. LLM 提取结构化信息
        search_text = "\n\n".join(
            f"[{i+1}] {r.title}\n{r.snippet}\nURL: {r.link}"
            for i, r in enumerate(results)
        )

        prompt = _EXTRACTION_PROMPT.replace("{search_results}", search_text)
        llm = self._get_llm()
        raw_response = await llm.chat(
            [{"role": "user", "content": prompt}],
            model="qwen3-max",  # 用 fast_model 提取
            temperature=0.2,
        )

        # 4. 解析为 Hotel 列表
        hotels = self._parse_hotels(raw_response)
        logger.info("Extracted %d hotels from search results", len(hotels))
        return hotels[:max_candidates]

    def _build_search_query(self, intent: ParsedIntent) -> str:
        """根据意图构建搜索关键词"""
        parts = []
        if intent.location:
            parts.append(intent.location)
        parts.append("酒店")

        if intent.budget_max:
            parts.append(f"{int(intent.budget_max)}元以内")
        if intent.style_preference:
            parts.append(intent.style_preference)

        for req in intent.extra_requirements[:3]:  # 最多取 3 个额外要求
            parts.append(req)

        return " ".join(parts)

    def _parse_hotels(self, raw: str) -> list[Hotel]:
        """解析 LLM 返回的 JSON 为 Hotel 列表"""
        try:
            text = raw.strip()
            if text.startswith("```"):
                text = text.split("\n", 1)[1]
                text = text.rsplit("```", 1)[0]
            data = json.loads(text)
        except (json.JSONDecodeError, IndexError) as e:
            logger.warning("Failed to parse hotels JSON: %s. Raw: %s", e, raw[:300])
            return []

        if not isinstance(data, list):
            data = [data]

        hotels: list[Hotel] = []
        for item in data:
            try:
                hotel = Hotel(
                    id=uuid.uuid4().hex[:12],
                    name=item.get("name", "未知酒店"),
                    address=item.get("address", ""),
                    city=item.get("city", ""),
                    brand=item.get("brand"),
                    star=item.get("star"),
                    rating=self._normalize_rating(item.get("rating")),
                    image_urls=item.get("image_urls", []),
                    tags=item.get("tags", []),
                )
                hotels.append(hotel)
            except Exception as e:
                logger.warning("Failed to parse hotel item: %s. Item: %s", e, item)
                continue

        return hotels

    def _normalize_rating(self, value: Any) -> float | None:
        """把外部评分归一化到 Hotel.rating 要求的 0-5 分制。"""
        try:
            rating = float(value)
        except (TypeError, ValueError):
            return None
        if rating < 0:
            return None
        if rating <= 5:
            return rating
        if rating <= 10:
            return round(rating / 2, 2)
        if rating <= 100:
            return round(rating / 20, 2)
        return None

