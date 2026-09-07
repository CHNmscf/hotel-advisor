"""EvidenceCard 数据模型单元测试 (Phase H)"""

from __future__ import annotations

import pytest
from datetime import datetime

from src.core.types import EvidenceDimension, EvidenceSentiment, SourceTier
from src.pipeline.evidence_card import EvidenceCard, _compute_canonical_hash


# ── 枚举类型测试 ─────────────────────────────────────────────────────────────


class TestEnums:
    """Phase H 新增枚举类型测试"""

    def test_source_tier_values(self):
        assert SourceTier.SEARCH_API.value == "search_api"
        assert SourceTier.PUBLIC_GUIDE.value == "public_guide"
        assert SourceTier.USER_UPLOAD.value == "user_upload"
        assert SourceTier.MANUAL_VERIFICATION.value == "manual_verification"
        assert SourceTier.LICENSED.value == "licensed"

    def test_evidence_sentiment_values(self):
        assert EvidenceSentiment.POSITIVE.value == "positive"
        assert EvidenceSentiment.NEGATIVE.value == "negative"
        assert EvidenceSentiment.MIXED.value == "mixed"
        assert EvidenceSentiment.NEUTRAL.value == "neutral"

    def test_evidence_dimension_values(self):
        dims = [d.value for d in EvidenceDimension]
        assert "location" in dims
        assert "service" in dims
        assert "hygiene" in dims
        assert "facility" in dims
        assert "noise" in dims
        assert "breakfast" in dims
        assert "value" in dims
        assert "traffic" in dims
        assert "family" in dims
        assert "business" in dims
        assert len(dims) == 10


# ── EvidenceCard 基础测试 ────────────────────────────────────────────────────


def _make_card(**overrides) -> EvidenceCard:
    """创建测试用证据卡"""
    defaults = {
        "hotel_uid": "abc123",
        "hotel_name": "全季酒店西湖店",
        "city": "杭州",
        "district": "西湖区",
        "source_tier": SourceTier.SEARCH_API,
        "source_platform": "serpapi_google_search",
        "source_url": "https://example.com/review/1",
        "evidence_text": "该酒店距离西湖步行约十五分钟，前台服务热情友好，房间整洁干净",
        "dimension": [EvidenceDimension.LOCATION, EvidenceDimension.SERVICE],
        "sentiment": EvidenceSentiment.POSITIVE,
    }
    defaults.update(overrides)
    return EvidenceCard(**defaults)


class TestEvidenceCard:
    """EvidenceCard 模型测试"""

    def test_create_valid_card(self):
        card = _make_card()
        assert card.hotel_uid == "abc123"
        assert card.hotel_name == "全季酒店西湖店"
        assert card.city == "杭州"
        assert card.source_tier == SourceTier.SEARCH_API
        assert card.is_summary is True
        assert card.confidence == 0.0
        assert card.risk_flags == []

    def test_evidence_id_auto_generated(self):
        card1 = _make_card()
        card2 = _make_card()
        assert card1.evidence_id != card2.evidence_id
        assert len(card1.evidence_id) == 36  # UUID format

    def test_source_url_required(self):
        with pytest.raises(ValueError, match="source_url"):
            _make_card(source_url="")

    def test_source_url_whitespace_only_rejected(self):
        with pytest.raises(ValueError):
            _make_card(source_url="   ")

    def test_compute_hashes(self):
        card = _make_card()
        card.compute_hashes()
        assert card.raw_hash != ""
        assert card.canonical_hash != ""
        assert len(card.raw_hash) == 16
        assert len(card.canonical_hash) == 16

    def test_same_text_same_raw_hash(self):
        card1 = _make_card()
        card2 = _make_card()
        card1.compute_hashes()
        card2.compute_hashes()
        assert card1.raw_hash == card2.raw_hash

    def test_canonical_hash_ignores_width(self):
        text1 = "酒店很好"
        text2 = "酒店很好"  # 全角
        h1 = _compute_canonical_hash(text1)
        h2 = _compute_canonical_hash(text2)
        assert h1 == h2

    def test_canonical_hash_ignores_whitespace(self):
        h1 = _compute_canonical_hash("酒店 很好")
        h2 = _compute_canonical_hash("酒店很好")
        assert h1 == h2

    def test_to_chroma_metadata(self):
        card = _make_card()
        card.compute_hashes()
        meta = card.to_chroma_metadata()
        assert meta["hotel_uid"] == "abc123"
        assert meta["hotel_id"] == "abc123"
        assert meta["city"] == "杭州"
        assert meta["status"] == "active"
        assert meta["visible_to_user"] is True
        assert meta["visible_to_admin"] is True
        assert meta["rag_scope"] == "review"
        assert meta["sentiment"] == "positive"
        assert "location" in meta["dimension"]
        assert isinstance(meta["confidence"], float)
        assert isinstance(meta["is_summary"], bool)

    def test_generate_hotel_uid(self):
        uid1 = EvidenceCard.generate_hotel_uid("全季酒店", "杭州")
        uid2 = EvidenceCard.generate_hotel_uid("全季酒店", "杭州")
        uid3 = EvidenceCard.generate_hotel_uid("亚朵酒店", "杭州")
        assert uid1 == uid2
        assert uid1 != uid3
        assert len(uid1) == 12

    def test_json_round_trip(self):
        card = _make_card()
        card.compute_hashes()
        card.confidence = 0.85
        card.risk_flags = ["evidence_count_low"]

        json_str = card.model_dump_json()
        restored = EvidenceCard.model_validate_json(json_str)

        assert restored.evidence_id == card.evidence_id
        assert restored.hotel_uid == card.hotel_uid
        assert restored.confidence == 0.85
        assert restored.risk_flags == ["evidence_count_low"]
        assert restored.dimension == card.dimension
        assert restored.sentiment == card.sentiment

    def test_confidence_range(self):
        card = _make_card(confidence=0.5)
        assert 0.0 <= card.confidence <= 1.0

        with pytest.raises(ValueError):
            _make_card(confidence=1.5)

        with pytest.raises(ValueError):
            _make_card(confidence=-0.1)

    def test_default_source_decl(self):
        card = _make_card()
        assert "Search API" in card.source_decl
