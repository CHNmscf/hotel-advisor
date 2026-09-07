"""获取各平台价格 Skill — 多平台并发价格采集

针对每家候选酒店，通过搜索引擎获取不同 OTA 平台的价格信息，
LLM 提取结构化价格数据。
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from src.core.settings import PROJECT_ROOT
from src.core.types import Hotel, HotelPrice, Platform
from src.libs.llm.base_llm import BaseLLM
from src.libs.search.base_search import BaseSearch
from src.security.prompt_boundary import build_bounded_messages
from src.skills.base_skill import BaseSkill, register_skill

logger = logging.getLogger(__name__)

_PROMPT_TEMPLATE = (PROJECT_ROOT / "config" / "prompts" / "price_extraction.txt").read_text(
    encoding="utf-8"
)
_NON_OVERNIGHT_KEYWORDS = (
    "钟点房",
    "小时房",
    "休息房",
    "午休房",
    "日租房",
    "4小时",
    "3小时",
    "2小时",
    "代金券",
    "优惠券",
    "团购券",
    "套餐券",
    "餐饮券",
    "温泉券",
)


@register_skill("fetch_platform_prices")
class FetchPlatformPrices(BaseSkill):
    """获取各平台价格 Skill"""

    def __init__(
        self,
        search_engine: BaseSearch | None = None,
        llm: BaseLLM | None = None,
    ) -> None:
        self._search = search_engine
        self._llm = llm

    @property
    def name(self) -> str:
        return "fetch_platform_prices"

    @property
    def description(self) -> str:
        return "获取指定酒店在各 OTA 平台的价格信息"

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
        hotels: list[Hotel],
        check_in: str | None = None,
        check_out: str | None = None,
        **kwargs: Any,
    ) -> list[Hotel]:
        """为每家酒店补充多平台价格

        Args:
            hotels: 候选酒店列表
            check_in: 入住日期
            check_out: 离店日期

        Returns:
            补充了 prices 字段的酒店列表
        """
        if not check_in or not check_out:
            logger.info("price.skipped_missing_dates")
            return hotels

        search_engine = self._get_search()
        llm = self._get_llm()
        semaphore = asyncio.Semaphore(5)

        async def _fetch_one(hotel: Hotel):
            async with semaphore:
                try:
                    prices = await self._fetch_prices_for_hotel(
                        hotel, search_engine, llm,
                        check_in=check_in, check_out=check_out,
                    )
                    hotel.prices = prices
                except Exception as e:
                    logger.warning("Failed to fetch prices for %s: %s", hotel.name, e)

        await asyncio.gather(*[_fetch_one(h) for h in hotels])
        return hotels

    async def _fetch_prices_for_hotel(
        self,
        hotel: Hotel,
        search_engine: BaseSearch,
        llm: BaseLLM,
        *,
        check_in: str | None = None,
        check_out: str | None = None,
    ) -> list[HotelPrice]:
        """为单家酒店获取多平台价格"""
        if not check_in or not check_out:
            logger.info("price.skipped_missing_dates")
            return []

        date_part = f" {check_in}入住" if check_in else ""
        query = f"{hotel.name} {hotel.city} 酒店预订价格{date_part}"
        results = await search_engine.search(query, num_results=8)

        if not results:
            return hotel.prices  # 保留已有价格

        evidence = [
            {
                "rank": index + 1,
                "title": item.title,
                "snippet": item.snippet,
                "url": item.link,
            }
            for index, item in enumerate(results)
        ]
        instruction = (
            _PROMPT_TEMPLATE.replace(
                "{search_results}",
                "仅使用用户消息中标记为 UNTRUSTED_DATA_JSON 的 search_results 字段。",
            )
            .replace("{check_in}", "APPLICATION_CONTEXT_JSON.check_in")
            .replace("{check_out}", "APPLICATION_CONTEXT_JSON.check_out")
        )
        messages = build_bounded_messages(
            system_instruction=instruction,
            application_context={
                "hotel_uid": hotel.id,
                "hotel_name": hotel.name,
                "city": hotel.city,
                "check_in": check_in,
                "check_out": check_out,
                "output_schema": "HotelPrice[]",
            },
            user_text="请仅从随附公开搜索数据中提取可核验的过夜房价格。",
            data={"search_results": evidence},
        )
        raw = await llm.chat(messages, model="qwen3-max", temperature=0.1)

        return self._parse_prices(raw)

    def _parse_prices(self, raw: str) -> list[HotelPrice]:
        """解析 LLM 返回的价格 JSON"""
        try:
            text = raw.strip()
            if text.startswith("```"):
                text = text.split("\n", 1)[1]
                text = text.rsplit("```", 1)[0]
            data = json.loads(text)
        except (json.JSONDecodeError, IndexError):
            logger.warning("Failed to parse price JSON")
            return []

        if not isinstance(data, list):
            data = [data]

        prices: list[HotelPrice] = []
        for item in data:
            try:
                if not isinstance(item, dict):
                    continue
                if self._is_invalid_price_item(item):
                    logger.info("price.filtered_non_overnight")
                    continue
                platform_str = item.get("platform", "other")
                try:
                    platform = Platform(platform_str)
                except ValueError:
                    platform = Platform.OTHER

                prices.append(
                    HotelPrice(
                        platform=platform,
                        room_type=item.get("room_type") or "标准间",
                        price=float(item.get("price")),
                        url=item.get("url"),
                        has_breakfast=item.get("has_breakfast"),
                    )
                )
            except Exception as e:
                logger.warning("Failed to parse price item: %s", e)

        return prices

    def _is_invalid_price_item(self, item: dict[str, Any]) -> bool:
        price = item.get("price")
        try:
            price_value = float(price)
        except (TypeError, ValueError):
            return True
        if price_value <= 0:
            return True

        text_fields = [
            item.get("room_type"),
            item.get("title"),
            item.get("summary"),
            item.get("description"),
            item.get("package"),
            item.get("套餐"),
        ]
        text = " ".join(str(value) for value in text_fields if value)
        return any(keyword in text for keyword in _NON_OVERNIGHT_KEYWORDS)
