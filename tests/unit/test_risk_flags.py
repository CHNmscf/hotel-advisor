"""风险标签检测器单元测试 (Phase H)"""

from __future__ import annotations

import pytest
from datetime import datetime, timedelta

from src.core.types import EvidenceDimension, EvidenceSentiment, SourceTier
from src.pipeline.evidence_card import EvidenceCard
from src.pipeline.risk_flags import (
    apply_evidence_flags,
    apply_hotel_flags,
    detect_evidence_flags,
    detect_hotel_flags,
)


def _make_card(
    source_tier: SourceTier = SourceTier.SEARCH_API,
    source_url: str = "https://example.com",
    source_decl: str = "Search API 公开摘要提炼",
    sentiment: EvidenceSentiment = EvidenceSentiment.POSITIVE,
    source_platform: str = "serpapi",
    collected_at: datetime | None = None,
    dimensions: list[EvidenceDimension] | None = None,
) -> EvidenceCard:
    card = EvidenceCard(
        hotel_uid="hotel1",
        hotel_name="测试酒店",
        city="杭州",
        source_tier=source_tier,
        source_platform=source_platform,
        source_url=source_url,
        source_decl=source_decl,
        evidence_text="该酒店位置很好距离景点很近服务态度热情友好环境优美",
        dimension=dimensions or [EvidenceDimension.LOCATION],
        sentiment=sentiment,
        collected_at=collected_at or datetime.now(),
    )
    card.compute_hashes()
    return card


class TestEvidenceFlags:
    def test_no_flags_for_valid_card(self):
        card = _make_card()
        flags = detect_evidence_flags(card)
        assert flags == []

    def test_upload_unverified(self):
        card = _make_card(
            source_tier=SourceTier.USER_UPLOAD,
            source_decl="短",
        )
        flags = detect_evidence_flags(card)
        assert "upload_unverified" in flags


class TestHotelFlags:
    def test_evidence_count_low(self):
        cards = [_make_card() for _ in range(3)]
        flags = detect_hotel_flags(cards)
        assert "evidence_count_low" in flags

    def test_no_count_low_with_enough(self):
        cards = [_make_card() for _ in range(10)]
        flags = detect_hotel_flags(cards)
        assert "evidence_count_low" not in flags

    def test_source_single_platform(self):
        cards = [_make_card(source_platform="serpapi") for _ in range(10)]
        flags = detect_hotel_flags(cards)
        assert "source_single_platform" in flags

    def test_no_single_platform_with_diverse(self):
        platforms = ["serpapi", "tavily", "google", "serpapi", "tavily",
                     "google", "serpapi", "tavily", "google", "serpapi"]
        cards = [_make_card(source_platform=p) for p in platforms]
        flags = detect_hotel_flags(cards)
        assert "source_single_platform" not in flags

    def test_stale_data(self):
        old = datetime.now() - timedelta(days=400)
        cards = [_make_card(collected_at=old) for _ in range(10)]
        flags = detect_hotel_flags(cards)
        assert "stale_data" in flags

    def test_recent_negative_spike(self):
        now = datetime.now()
        # 6 negative cards in last 90 days
        cards = [
            _make_card(
                sentiment=EvidenceSentiment.NEGATIVE,
                collected_at=now - timedelta(days=i),
            )
            for i in range(6)
        ]
        flags = detect_hotel_flags(cards, now=now)
        assert "recent_negative_spike" in flags

    def test_conflicting_evidence(self):
        cards = [
            _make_card(
                sentiment=EvidenceSentiment.POSITIVE,
                dimensions=[EvidenceDimension.HYGIENE],
            )
            for _ in range(3)
        ] + [
            _make_card(
                sentiment=EvidenceSentiment.NEGATIVE,
                dimensions=[EvidenceDimension.HYGIENE],
            )
            for _ in range(3)
        ]
        flags = detect_hotel_flags(cards)
        assert "conflicting_evidence" in flags

    def test_empty_returns_count_low(self):
        flags = detect_hotel_flags([])
        assert "evidence_count_low" in flags


class TestApplyFlags:
    def test_apply_evidence_flags_batch(self):
        cards = [_make_card() for _ in range(5)]
        result = apply_evidence_flags(cards)
        assert len(result) == 5

    def test_apply_hotel_flags_batch(self):
        cards = [_make_card() for _ in range(3)]
        result = apply_hotel_flags(cards)
        for card in result:
            assert "evidence_count_low" in card.risk_flags
