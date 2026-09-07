"""置信度打分器单元测试 (Phase H)"""

from __future__ import annotations

import pytest
from datetime import datetime, timedelta

from src.core.types import EvidenceDimension, EvidenceSentiment, SourceTier
from src.pipeline.confidence import (
    compute_evidence_confidence,
    compute_hotel_review_confidence,
    score_evidence_batch,
)
from src.pipeline.evidence_card import EvidenceCard


def _make_card(
    text: str = "该酒店位置很好距离景点很近服务态度热情友好",
    source_tier: SourceTier = SourceTier.SEARCH_API,
    source_platform: str = "serpapi",
    dimensions: list[EvidenceDimension] | None = None,
    sentiment: EvidenceSentiment = EvidenceSentiment.POSITIVE,
    collected_at: datetime | None = None,
    event_time: datetime | None = None,
) -> EvidenceCard:
    card = EvidenceCard(
        hotel_uid="hotel1",
        hotel_name="测试酒店",
        city="杭州",
        source_tier=source_tier,
        source_platform=source_platform,
        source_url="https://example.com",
        evidence_text=text,
        dimension=dimensions or [EvidenceDimension.LOCATION],
        sentiment=sentiment,
        collected_at=collected_at or datetime.now(),
        event_time=event_time,
        time_confidence=0.95 if event_time else 0.2,
    )
    card.compute_hashes()
    return card


class TestEvidenceConfidence:
    def test_returns_float_in_range(self):
        card = _make_card()
        conf = compute_evidence_confidence(card)
        assert isinstance(conf, float)
        assert 0.0 <= conf <= 1.0

    def test_licensed_source_higher(self):
        card_api = _make_card(source_tier=SourceTier.SEARCH_API)
        card_licensed = _make_card(source_tier=SourceTier.LICENSED)
        c1 = compute_evidence_confidence(card_api)
        c2 = compute_evidence_confidence(card_licensed)
        assert c2 > c1

    def test_recent_higher_than_old(self):
        now = datetime.now()
        card_recent = _make_card(collected_at=now, event_time=now)
        card_old = _make_card(collected_at=now, event_time=now - timedelta(days=400))
        c1 = compute_evidence_confidence(card_recent, now=now)
        c2 = compute_evidence_confidence(card_old, now=now)
        assert c1 > c2

    def test_multi_dimension_higher(self):
        card_single = _make_card(dimensions=[EvidenceDimension.LOCATION])
        card_multi = _make_card(dimensions=[
            EvidenceDimension.LOCATION,
            EvidenceDimension.SERVICE,
            EvidenceDimension.HYGIENE,
        ])
        c1 = compute_evidence_confidence(card_single)
        c2 = compute_evidence_confidence(card_multi)
        assert c2 > c1

    def test_cross_source_boost(self):
        card = _make_card(source_platform="serpapi")
        peers_single = [card]
        peers_multi = [
            card,
            _make_card(source_platform="tavily"),
            _make_card(source_platform="google"),
        ]
        c1 = compute_evidence_confidence(card, peers_single)
        c2 = compute_evidence_confidence(card, peers_multi)
        assert c2 > c1


class TestScoreBatch:
    def test_scores_all_cards(self):
        cards = [_make_card() for _ in range(5)]
        scored = score_evidence_batch(cards)
        assert len(scored) == 5
        for card in scored:
            assert card.confidence > 0.0


class TestHotelReviewConfidence:
    def test_empty_returns_zero(self):
        assert compute_hotel_review_confidence([]) == 0.0

    def test_returns_float_in_range(self):
        cards = [_make_card() for _ in range(10)]
        score_evidence_batch(cards)
        rc = compute_hotel_review_confidence(cards)
        assert 0.0 <= rc <= 1.0

    def test_more_evidence_higher(self):
        cards_few = [_make_card() for _ in range(3)]
        cards_many = [_make_card() for _ in range(25)]
        score_evidence_batch(cards_few)
        score_evidence_batch(cards_many)
        rc_few = compute_hotel_review_confidence(cards_few)
        rc_many = compute_hotel_review_confidence(cards_many)
        assert rc_many > rc_few

    def test_diverse_sources_higher(self):
        cards_single = [_make_card(source_platform="serpapi") for _ in range(10)]
        cards_diverse = [
            _make_card(source_platform=p) for p in
            ["serpapi", "tavily", "google", "serpapi", "tavily",
             "google", "serpapi", "tavily", "google", "serpapi"]
        ]
        score_evidence_batch(cards_single)
        score_evidence_batch(cards_diverse)
        rc1 = compute_hotel_review_confidence(cards_single)
        rc2 = compute_hotel_review_confidence(cards_diverse)
        assert rc2 > rc1
