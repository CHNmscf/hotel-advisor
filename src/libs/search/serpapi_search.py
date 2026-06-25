"""SerpAPI 搜索引擎实现

通过 google-search-results 库调用 SerpAPI，
返回标准化的 SearchResult / ImageSearchResult。
"""

from __future__ import annotations

import logging
from typing import Any

from serpapi import GoogleSearch
from tenacity import retry, stop_after_attempt, wait_exponential

from src.core.settings import get_settings
from src.libs.search.base_search import (
    BaseSearch,
    ImageSearchResult,
    SearchResult,
)

logger = logging.getLogger(__name__)


class SerpAPISearch(BaseSearch):
    """SerpAPI 搜索引擎实现"""

    def __init__(self) -> None:
        self._settings = get_settings().search
        self._api_key = self._settings.api_key

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=1, max=10))
    async def search(
        self,
        query: str,
        *,
        num_results: int = 10,
        location: str | None = None,
    ) -> list[SearchResult]:
        params: dict[str, Any] = {
            "q": query,
            "api_key": self._api_key,
            "engine": "google",
            "num": num_results,
            "hl": "zh-CN",
            "gl": "cn",
        }
        if location:
            params["location"] = location

        search = GoogleSearch(params)
        results = search.get_dict()

        organic = results.get("organic_results", [])
        return [
            SearchResult(
                title=item.get("title", ""),
                link=item.get("link", ""),
                snippet=item.get("snippet", ""),
                source=item.get("source", ""),
                thumbnail=item.get("thumbnail"),
                extra={
                    k: v
                    for k, v in item.items()
                    if k not in ("title", "link", "snippet", "source", "thumbnail", "position")
                },
            )
            for item in organic[:num_results]
        ]

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=1, max=10))
    async def search_images(
        self,
        query: str,
        *,
        num_results: int = 10,
    ) -> list[ImageSearchResult]:
        params: dict[str, Any] = {
            "q": query,
            "api_key": self._api_key,
            "engine": "google_images",
            "num": num_results,
            "hl": "zh-CN",
        }

        search = GoogleSearch(params)
        results = search.get_dict()

        images = results.get("images_results", [])
        return [
            ImageSearchResult(
                title=item.get("title", ""),
                image_url=item.get("original", ""),
                thumbnail_url=item.get("thumbnail", ""),
                source_url=item.get("link", ""),
                width=item.get("original_width"),
                height=item.get("original_height"),
            )
            for item in images[:num_results]
        ]
