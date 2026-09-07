"""离线证据管道端到端集成测试 (Phase H)

使用 mock Search / LLM / Ingestion 隔离外部依赖，验证：
搜索结果 → LLM 提炼 → 清洗 → 去重 → 采样 → 置信度/风险标签 → 入库入口 → 审计日志。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.libs.llm.base_llm import BaseLLM
from src.libs.search.base_search import BaseSearch, ImageSearchResult, SearchResult
from src.pipeline.query_templates import SeedHotel
from src.pipeline.run_offline import OfflinePipeline, OfflinePipelineConfig


class MockSearch(BaseSearch):
    async def search(
        self,
        query: str,
        *,
        num_results: int = 10,
        location: str | None = None,
    ) -> list[SearchResult]:
        hotel_name = query.split()[0]
        return [
            SearchResult(
                title=f"{hotel_name} 入住体验",
                link=f"https://example.com/{hotel_name}/review",
                snippet=f"{hotel_name} 位置便利，步行到地铁站约五分钟，房间整洁，前台响应速度较快。",
                source="mock_search",
            )
        ]

    async def search_images(
        self,
        query: str,
        *,
        num_results: int = 10,
    ) -> list[ImageSearchResult]:
        return []


class MockLLM(BaseLLM):
    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        content = messages[0]["content"]
        hotel_name = "测试酒店"
        if "全季酒店" in content:
            hotel_name = "全季酒店杭州西湖店"
        elif "亚朵酒店" in content:
            hotel_name = "亚朵酒店杭州西湖店"

        return json.dumps(
            [
                {
                    "evidence_text": f"{hotel_name}位置便利，步行到地铁站约五分钟，房间整洁，前台响应速度较快",
                    "dimension": ["location", "traffic", "hygiene", "service"],
                    "sentiment": "positive",
                    "source_url": f"https://example.com/{hotel_name}/review",
                    "review_time_hint": "近90天",
                }
            ],
            ensure_ascii=False,
        )

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [[0.1] * 8 for _ in texts]


@pytest.mark.asyncio
async def test_offline_evidence_pipeline_end_to_end(monkeypatch, tmp_path: Path):
    config = OfflinePipelineConfig(
        audit_log_path=str(tmp_path),
        enable_audit_shadow=False,
    )
    pipeline = OfflinePipeline(
        search_engine=MockSearch(),
        llm=MockLLM(),
        config=config,
    )

    ingested_cards = []

    async def fake_ingest(cards, collection_name=None):
        ingested_cards.extend(cards)
        return len(cards)

    monkeypatch.setattr(pipeline._ingestion, "ingest_evidence", fake_ingest)

    report = await pipeline.run(
        seed_hotels=[
            SeedHotel(name="全季酒店杭州西湖店", city="杭州", district="西湖区"),
            SeedHotel(name="亚朵酒店杭州西湖店", city="杭州", district="西湖区"),
        ]
    )

    assert report["status"] == "completed"
    assert report["raw_evidence"] >= 2
    assert report["chunks_ingested"] == len(ingested_cards)
    assert ingested_cards
    assert all(card.source_url for card in ingested_cards)
    assert all(card.confidence > 0 for card in ingested_cards)
    assert all(card.canonical_hash for card in ingested_cards)
    assert list(tmp_path.glob("*.jsonl"))
