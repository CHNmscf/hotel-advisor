"""过期管理器单元测试 (Phase H)"""

from __future__ import annotations

import pytest
from datetime import datetime, timedelta

from src.core.types import EvidenceDimension, EvidenceSentiment, SourceTier
from src.pipeline.evidence_card import EvidenceCard
from src.pipeline.expiration import ExpirationConfig, ExpirationManager, ExpirationStatus


def _make_card(
    source_tier: SourceTier = SourceTier.SEARCH_API,
    collected_at: datetime | None = None,
    confidence: float = 0.7,
) -> EvidenceCard:
    card = EvidenceCard(
        hotel_uid="hotel1",
        hotel_name="测试酒店",
        city="杭州",
        source_tier=source_tier,
        source_platform="serpapi",
        source_url="https://example.com",
        evidence_text="该酒店位置很好距离景点很近服务态度热情友好环境优美",
        dimension=[EvidenceDimension.LOCATION],
        sentiment=EvidenceSentiment.POSITIVE,
        collected_at=collected_at or datetime.now(),
        confidence=confidence,
    )
    card.compute_hashes()
    return card


class TestExpirationStatus:
    def test_enum_values(self):
        assert ExpirationStatus.FRESH.value == "fresh"
        assert ExpirationStatus.SOFT_EXPIRED.value == "soft_expired"
        assert ExpirationStatus.HARD_EXPIRED.value == "hard_expired"


class TestExpirationManager:
    def test_fresh_card(self):
        mgr = ExpirationManager()
        card = _make_card(collected_at=datetime.now())
        status = mgr.check_status(card)
        assert status == ExpirationStatus.FRESH

    def test_soft_expired_search_api(self):
        config = ExpirationConfig(
            search_api_soft_days=30,
            search_api_hard_days=90,
        )
        mgr = ExpirationManager(config)
        card = _make_card(
            source_tier=SourceTier.SEARCH_API,
            collected_at=datetime.now() - timedelta(days=45),
        )
        status = mgr.check_status(card)
        assert status == ExpirationStatus.SOFT_EXPIRED

    def test_hard_expired_search_api(self):
        config = ExpirationConfig(
            search_api_soft_days=30,
            search_api_hard_days=90,
        )
        mgr = ExpirationManager(config)
        card = _make_card(
            source_tier=SourceTier.SEARCH_API,
            collected_at=datetime.now() - timedelta(days=100),
        )
        status = mgr.check_status(card)
        assert status == ExpirationStatus.HARD_EXPIRED

    def test_manual_longer_lifespan(self):
        config = ExpirationConfig(
            manual_soft_days=60,
            manual_hard_days=180,
        )
        mgr = ExpirationManager(config)
        card = _make_card(
            source_tier=SourceTier.MANUAL_VERIFICATION,
            collected_at=datetime.now() - timedelta(days=50),
        )
        status = mgr.check_status(card)
        assert status == ExpirationStatus.FRESH

    def test_guide_longest_lifespan(self):
        config = ExpirationConfig(
            guide_soft_days=180,
            guide_hard_days=365,
        )
        mgr = ExpirationManager(config)
        card = _make_card(
            source_tier=SourceTier.PUBLIC_GUIDE,
            collected_at=datetime.now() - timedelta(days=100),
        )
        status = mgr.check_status(card)
        assert status == ExpirationStatus.FRESH

    def test_apply_expiration_soft_reduces_confidence(self):
        config = ExpirationConfig(search_api_soft_days=30, search_api_hard_days=90)
        mgr = ExpirationManager(config)
        card = _make_card(
            collected_at=datetime.now() - timedelta(days=45),
            confidence=0.8,
        )
        result = mgr.apply_expiration([card], remove_hard_expired=False)
        assert len(result) == 1
        assert result[0].confidence < 0.8

    def test_apply_expiration_hard_removes(self):
        config = ExpirationConfig(search_api_soft_days=30, search_api_hard_days=90)
        mgr = ExpirationManager(config)
        card = _make_card(collected_at=datetime.now() - timedelta(days=100))
        result = mgr.apply_expiration([card], remove_hard_expired=True)
        assert len(result) == 0

    def test_apply_expiration_hard_keeps_if_flag_false(self):
        config = ExpirationConfig(search_api_soft_days=30, search_api_hard_days=90)
        mgr = ExpirationManager(config)
        card = _make_card(collected_at=datetime.now() - timedelta(days=100))
        result = mgr.apply_expiration([card], remove_hard_expired=False)
        assert len(result) == 1
        # hard expired card is kept but confidence unchanged (not removed)

    def test_mixed_batch(self):
        config = ExpirationConfig(search_api_soft_days=30, search_api_hard_days=90)
        mgr = ExpirationManager(config)
        now = datetime.now()
        cards = [
            _make_card(collected_at=now),                           # fresh
            _make_card(collected_at=now - timedelta(days=45)),      # soft
            _make_card(collected_at=now - timedelta(days=100)),     # hard
        ]
        result = mgr.apply_expiration(cards, remove_hard_expired=True)
        assert len(result) == 2  # hard removed
        confidences = [c.confidence for c in result]
        assert confidences[0] > confidences[1]  # fresh > soft

    def test_empty_input(self):
        mgr = ExpirationManager()
        result = mgr.apply_expiration([])
        assert result == []
