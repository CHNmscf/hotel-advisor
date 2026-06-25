"""Tavily 搜索引擎实现

Tavily 是面向 AI Agent 的搜索 API，原生支持 LLM 友好的结构化输出。
免费额度：1000 次/月，足以覆盖开发与小规模演示。

文档：https://docs.tavily.com/docs/rest-api/api-reference
"""

from __future__ import annotations

import logging
from typing import Any

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from src.core.settings import get_settings
from src.libs.search.base_search import (
    BaseSearch,
    ImageSearchResult,
    SearchResult,
)

logger = logging.getLogger(__name__)

TAVILY_ENDPOINT = "https://api.tavily.com/search"


class TavilySearch(BaseSearch):
    """Tavily 搜索引擎实现"""

    def __init__(self) -> None:
        self._settings = get_settings().search
        self._api_key = self._settings.api_key
        if not self._api_key or not self._api_key.startswith("tvly-"):
            logger.warning("Tavily API key 未配置或格式异常（应以 tvly- 开头）")

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=1, max=10))
    async def search(
        self,
        query: str,
        *,
        num_results: int = 10,
        location: str | None = None,
    ) -> list[SearchResult]:
        # Tavily 没有专门的 location 参数，把它拼到 query 里
        full_query = f"{query} {location}" if location else query

        # Tavily API 上限 max_results 为 20
        capped = min(num_results, 20)

        payload: dict[str, Any] = {
            "query": full_query,
            "search_depth": "basic",  # basic / advanced
            "max_results": capped,
            "include_images": False,
            "include_answer": False,
            "include_raw_content": False,
        }

        # 支持两种鉴权方式：body 里的 api_key 和 Authorization Bearer header
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._api_key}",
        }
        payload["api_key"] = self._api_key  # 兼容旧版

        logger.info("Tavily search query=%r max=%d", full_query, capped)

        async with httpx.AsyncClient(timeout=30.0) as client:
            try:
                resp = await client.post(TAVILY_ENDPOINT, json=payload, headers=headers)
            except httpx.HTTPError as e:
                logger.error("Tavily request failed: %s", e)
                raise

            if resp.status_code != 200:
                body_preview = resp.text[:500] if resp.text else "(empty body)"
                logger.error(
                    "Tavily HTTP %d: %s | key_prefix=%s",
                    resp.status_code,
                    body_preview,
                    (self._api_key[:12] + "...") if self._api_key else "(空)",
                )
                resp.raise_for_status()

            data = resp.json()

        results = data.get("results", [])
        logger.info("Tavily returned %d results", len(results))
        return [
            SearchResult(
                title=item.get("title", ""),
                link=item.get("url", ""),
                snippet=item.get("content", ""),
                source=_extract_domain(item.get("url", "")),
                thumbnail=None,
                extra={
                    "score": item.get("score", 0.0),
                    "published_date": item.get("published_date"),
                },
            )
            for item in results[:capped]
        ]

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=1, max=10))
    async def search_images(
        self,
        query: str,
        *,
        num_results: int = 10,
    ) -> list[ImageSearchResult]:
        """Tavily 也支持图片搜索（include_images=True）"""
        payload: dict[str, Any] = {
            "api_key": self._api_key,
            "query": query,
            "search_depth": "basic",
            "max_results": num_results,
            "include_images": True,
            "include_image_descriptions": True,
            "include_answer": False,
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(TAVILY_ENDPOINT, json=payload)
            resp.raise_for_status()
            data = resp.json()

        # Tavily 返回 images 是 URL 字符串列表（basic 模式）
        # 或带描述的对象列表（include_image_descriptions=True）
        images = data.get("images", [])
        results: list[ImageSearchResult] = []
        for item in images[:num_results]:
            if isinstance(item, str):
                results.append(ImageSearchResult(image_url=item))
            elif isinstance(item, dict):
                results.append(
                    ImageSearchResult(
                        title=item.get("description", ""),
                        image_url=item.get("url", ""),
                        source_url=item.get("url", ""),
                    )
                )
        return results


def _extract_domain(url: str) -> str:
    """从 URL 提取域名作为 source 标识"""
    if not url:
        return ""
    try:
        from urllib.parse import urlparse
        return urlparse(url).netloc.replace("www.", "")
    except Exception:
        return ""
