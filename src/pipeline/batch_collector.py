"""批量采集编排器 (Phase H)

通过 provider semaphore + city semaphore 控制并发，
使用 exponential backoff + jitter 实现频率控制和重试。
复用现有 BaseSearch 抽象（TavilySearch / SerpAPISearch）。
"""

from __future__ import annotations

import asyncio
import logging
import random
from dataclasses import dataclass, field
from typing import Any

from src.libs.search.base_search import BaseSearch, SearchResult
from src.pipeline.query_templates import GeneratedQuery

logger = logging.getLogger(__name__)


@dataclass
class CollectorConfig:
    """采集器配置"""

    provider_concurrency: int = 3
    city_concurrency: int = 2
    max_retry: int = 3
    base_backoff_ms: int = 800
    jitter: float = 0.2
    candidates_per_hotel: int = 30
    num_results_per_query: int = 10


@dataclass
class CollectionResult:
    """单次采集结果"""

    query: GeneratedQuery
    results: list[SearchResult] = field(default_factory=list)
    error: str | None = None
    retry_count: int = 0


class BatchCollector:
    """批量采集编排器

    通过信号量控制 provider 和 city 级别的并发度，
    使用 exponential backoff 和 jitter 实现重试和频控。
    """

    def __init__(
        self,
        search_engine: BaseSearch,
        config: CollectorConfig | None = None,
    ):
        self._search = search_engine
        self._config = config or CollectorConfig()
        self._provider_sem = asyncio.Semaphore(self._config.provider_concurrency)
        self._city_sems: dict[str, asyncio.Semaphore] = {}
        self._stats = {"total": 0, "success": 0, "failed": 0, "retried": 0}

    def _get_city_sem(self, city: str) -> asyncio.Semaphore:
        """获取城市级信号量（惰性创建）"""
        if city not in self._city_sems:
            self._city_sems[city] = asyncio.Semaphore(self._config.city_concurrency)
        return self._city_sems[city]

    async def _backoff_delay(self, attempt: int) -> None:
        """指数退避 + 抖动"""
        base_s = self._config.base_backoff_ms / 1000.0
        delay = base_s * (2 ** attempt)
        jitter_range = delay * self._config.jitter
        delay += random.uniform(-jitter_range, jitter_range)
        delay = max(0.1, delay)
        await asyncio.sleep(delay)

    async def _execute_single_query(
        self,
        query: GeneratedQuery,
    ) -> CollectionResult:
        """执行单个搜索查询（带重试）"""
        city = query.city or "unknown"
        city_sem = self._get_city_sem(city)
        result = CollectionResult(query=query)

        for attempt in range(self._config.max_retry + 1):
            try:
                async with self._provider_sem:
                    async with city_sem:
                        search_results = await self._search.search(
                            query.query,
                            num_results=self._config.num_results_per_query,
                        )
                        result.results = search_results
                        result.retry_count = attempt
                        self._stats["success"] += 1
                        if attempt > 0:
                            self._stats["retried"] += 1
                        return result
            except Exception as e:
                logger.warning(
                    "Query '%s' failed (attempt %d/%d): %s",
                    query.query,
                    attempt + 1,
                    self._config.max_retry + 1,
                    str(e),
                )
                if attempt < self._config.max_retry:
                    await self._backoff_delay(attempt)
                else:
                    result.error = str(e)
                    self._stats["failed"] += 1

        return result

    async def collect(
        self,
        queries: list[GeneratedQuery],
    ) -> list[CollectionResult]:
        """批量执行搜索查询

        Args:
            queries: 待执行的搜索查询列表

        Returns:
            所有查询的采集结果列表
        """
        self._stats = {"total": len(queries), "success": 0, "failed": 0, "retried": 0}

        logger.info("Starting batch collection: %d queries", len(queries))

        tasks = [self._execute_single_query(q) for q in queries]
        results = await asyncio.gather(*tasks)

        logger.info(
            "Batch collection complete: %d total, %d success, %d failed, %d retried",
            self._stats["total"],
            self._stats["success"],
            self._stats["failed"],
            self._stats["retried"],
        )

        return list(results)

    async def collect_for_hotel(
        self,
        queries: list[GeneratedQuery],
        max_candidates: int | None = None,
    ) -> list[SearchResult]:
        """为单家酒店采集并合并结果（去重 URL）

        Args:
            queries: 该酒店的搜索查询列表
            max_candidates: 最大候选片段数，默认使用配置值

        Returns:
            去重后的搜索结果列表
        """
        max_c = max_candidates or self._config.candidates_per_hotel
        results = await self.collect(queries)

        # 合并并按 URL 去重
        seen_urls: set[str] = set()
        merged: list[SearchResult] = []

        for r in results:
            if r.error:
                continue
            for sr in r.results:
                if sr.link and sr.link not in seen_urls:
                    seen_urls.add(sr.link)
                    merged.append(sr)
                    if len(merged) >= max_c:
                        return merged

        return merged

    @property
    def stats(self) -> dict[str, Any]:
        """返回采集统计信息"""
        return dict(self._stats)
