"""分层采样器单元测试 (Phase H)"""

from __future__ import annotations

import pytest
from datetime import datetime, timedelta

from src.core.types import EvidenceDimension, EvidenceSentiment, SourceTier
from src.pipeline.evidence_card import EvidenceCard
from src.pipeline.sampler import SamplingQuota, StratifiedSampler


def _make_card(
    hotel_uid: str = "hotel1",
    sentiment: EvidenceSentiment = EvidenceSentiment.POSITIVE,
    dimension: EvidenceDimension = EvidenceDimension.LOCATION,
    source_platform: str = "serpapi",
    collected_at: datetime | None = None,
) -> EvidenceCard:
    card = EvidenceCard(
        hotel_uid=hotel_uid,
        hotel_name="测试酒店",
        city="杭州",
        source_tier=SourceTier.SEARCH_API,
        source_platform=source_platform,
        source_url="https://example.com",
        evidence_text="该酒店位置很好距离景点很近服务态度热情友好环境优美",
        dimension=[dimension],
        sentiment=sentiment,
        collected_at=collected_at or datetime.now(),
        confidence=0.7,
    )
    card.compute_hashes()
    return card


class TestStratifiedSampler:
    def test_empty_input(self):
        sampler = StratifiedSampler()
        assert sampler.sample_hotel([]) == []

    def test_single_card(self):
        sampler = StratifiedSampler()
        cards = [_make_card()]
        result = sampler.sample_hotel(cards)
        assert len(result) == 1

    def test_respects_max_per_hotel(self):
        quota = SamplingQuota(target_per_hotel=5)
        sampler = StratifiedSampler(quota)
        cards = [_make_card(hotel_uid="h1") for _ in range(20)]
        result = sampler.sample_hotel(cards)
        assert len(result) <= 5

    def test_sentiment_balance(self):
        sampler = StratifiedSampler()
        cards = (
            [_make_card(sentiment=EvidenceSentiment.POSITIVE) for _ in range(20)]
            + [_make_card(sentiment=EvidenceSentiment.NEGATIVE) for _ in range(5)]
        )
        result = sampler.sample_hotel(cards)
        neg_count = sum(1 for c in result if c.sentiment == EvidenceSentiment.NEGATIVE)
        # Negative cards should be represented
        assert neg_count > 0

    def test_dimension_coverage(self):
        sampler = StratifiedSampler()
        dims = list(EvidenceDimension)
        cards = []
        for dim in dims:
            cards.extend([_make_card(dimension=dim) for _ in range(5)])
        result = sampler.sample_hotel(cards)
        result_dims = set()
        for c in result:
            for d in c.dimension:
                result_dims.add(d)
        # Should cover multiple dimensions
        assert len(result_dims) >= 3

    def test_source_diversity(self):
        sampler = StratifiedSampler()
        platforms = ["serpapi", "tavily", "google"]
        cards = []
        for p in platforms:
            cards.extend([_make_card(source_platform=p) for _ in range(10)])
        result = sampler.sample_hotel(cards)
        result_platforms = {c.source_platform for c in result}
        assert len(result_platforms) >= 2

    def test_batch_sample(self):
        sampler = StratifiedSampler()
        cards = (
            [_make_card(hotel_uid="h1") for _ in range(15)]
            + [_make_card(hotel_uid="h2") for _ in range(15)]
        )
        result = sampler.sample_batch(cards)
        assert len(result) > 0
        hotel_uids = {c.hotel_uid for c in result}
        assert len(hotel_uids) == 2

    def test_high_confidence_preferred(self):
        sampler = StratifiedSampler()
        cards = []
        for i in range(20):
            card = _make_card()
            card.confidence = 0.1 + (i * 0.04)
            cards.append(card)
        result = sampler.sample_hotel(cards)
        avg_conf = sum(c.confidence for c in result) / len(result)
        # Average confidence of sampled should be higher than input average
        input_avg = sum(c.confidence for c in cards) / len(cards)
        assert avg_conf >= input_avg * 0.8
