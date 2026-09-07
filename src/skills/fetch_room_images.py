"""获取房间图片 Skill — SerpAPI Images 搜索酒店房间实拍"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from src.core.types import Hotel
from src.libs.search.base_search import BaseSearch
from src.skills.base_skill import BaseSkill, register_skill

logger = logging.getLogger(__name__)


@register_skill("fetch_room_images")
class FetchRoomImages(BaseSkill):
    """获取酒店房间图片 Skill"""

    def __init__(self, search_engine: BaseSearch | None = None) -> None:
        self._search = search_engine

    @property
    def name(self) -> str:
        return "fetch_room_images"

    @property
    def description(self) -> str:
        return "通过图片搜索获取酒店房间实拍图片"

    def _get_search(self) -> BaseSearch:
        if self._search is None:
            from src.libs.search import get_search
            self._search = get_search()
        return self._search

    async def execute(
        self,
        *,
        hotels: list[Hotel],
        max_images_per_hotel: int = 3,
        **kwargs: Any,
    ) -> list[Hotel]:
        """为每家酒店补充房间图片 URL

        Args:
            hotels: 候选酒店列表
            max_images_per_hotel: 每家最多获取的图片数

        Returns:
            补充了 image_urls 的酒店列表
        """
        search_engine = self._get_search()
        semaphore = asyncio.Semaphore(5)

        async def _fetch_one(hotel: Hotel):
            if hotel.image_urls:
                return  # 已有图片则跳过
            async with semaphore:
                try:
                    query = f"{hotel.name} {hotel.city} 房间实拍"
                    results = await search_engine.search_images(
                        query, num_results=max_images_per_hotel
                    )
                    hotel.image_urls = [r.image_url for r in results if r.image_url]
                except Exception as e:
                    logger.warning("Failed to fetch images for %s: %s", hotel.name, e)

        await asyncio.gather(*[_fetch_one(h) for h in hotels])
        return hotels
