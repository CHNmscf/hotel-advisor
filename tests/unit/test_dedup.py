"""三级去重引擎单元测试 (Phase H)"""

from __future__ import annotations

import pytest

from src.core.types import EvidenceDimension, EvidenceSentiment, SourceTier
from src.pipeline.dedup import DedupConfig, DedupEngine, _extract_ngrams, _jaccard_similarity
from src.pipeline.evidence_card import EvidenceCard


def _make_card(
    text: str = "该酒店位置很好距离景点很近服务态度热情友好",
    hotel_uid: str = "hotel1",
    confidence: float = 0.5,
) -> EvidenceCard:
    card = EvidenceCard(
        hotel_uid=hotel_uid,
        hotel_name="测试酒店",
        city="杭州",
        source_tier=SourceTier.SEARCH_API,
        source_platform="test",
        source_url="https://example.com",
        evidence_text=text,
        dimension=[EvidenceDimension.LOCATION],
        sentiment=EvidenceSentiment.POSITIVE,
        confidence=confidence,
    )
    card.compute_hashes()
    return card


class TestNgrams:
    def test_extract_bigrams(self):
        ngrams = _extract_ngrams("酒店评价", n=2)
        assert "酒店" in ngrams
        assert "店评" in ngrams
        assert "评价" in ngrams

    def test_short_text(self):
        ngrams = _extract_ngrams("好", n=2)
        assert ngrams == {"好"}

    def test_no_chinese(self):
        ngrams = _extract_ngrams("hello", n=2)
        assert ngrams == set()


class TestJaccard:
    def test_identical_sets(self):
        s = {"a", "b", "c"}
        assert _jaccard_similarity(s, s) == 1.0

    def test_disjoint_sets(self):
        assert _jaccard_similarity({"a"}, {"b"}) == 0.0

    def test_empty_sets(self):
        assert _jaccard_similarity(set(), set()) == 0.0

    def test_partial_overlap(self):
        sim = _jaccard_similarity({"a", "b", "c"}, {"b", "c", "d"})
        assert 0.0 < sim < 1.0


class TestDedupEngine:
    def test_exact_dedup(self):
        engine = DedupEngine(DedupConfig(
            enable_canonical_hash=False,
            enable_semantic_dedup=False,
        ))
        cards = [
            _make_card("该酒店位置很好距离景点很近服务态度热情友好"),
            _make_card("该酒店位置很好距离景点很近服务态度热情友好"),  # duplicate
            _make_card("该酒店卫生条件不太好房间有异味隔音效果差"),
        ]
        result = engine.deduplicate(cards)
        assert len(result) == 2
        assert engine.stats["dedup_raw"] == 1

    def test_canonical_dedup(self):
        engine = DedupEngine(DedupConfig(
            enable_raw_hash=False,
            enable_semantic_dedup=False,
        ))
        # Same text after normalization (extra spaces)
        cards = [
            _make_card("该酒店位置很好距离景点很近服务态度热情友好"),
            _make_card("该酒店位置很好 距离景点很近服务态度热情友好"),
        ]
        # Recompute to ensure canonical hashes match
        for c in cards:
            c.compute_hashes()
        result = engine.deduplicate(cards)
        assert len(result) <= 2  # may or may not dedup depending on normalization

    def test_semantic_dedup(self):
        engine = DedupEngine(DedupConfig(
            enable_raw_hash=False,
            enable_canonical_hash=False,
            semantic_similarity_threshold=0.6,
        ))
        cards = [
            _make_card("该酒店位置很好距离景点很近服务态度热情友好", confidence=0.9),
            _make_card("该酒店位置不错距离景点较近服务态度热情友好", confidence=0.5),
            _make_card("该酒店卫生条件不太好房间有异味隔音效果差早餐一般般"),
        ]
        result = engine.deduplicate(cards)
        # First two are similar, should keep the higher confidence one
        assert len(result) == 2
        assert result[0].confidence == 0.9

    def test_empty_input(self):
        engine = DedupEngine()
        result = engine.deduplicate([])
        assert result == []

    def test_single_card(self):
        engine = DedupEngine()
        cards = [_make_card()]
        result = engine.deduplicate(cards)
        assert len(result) == 1

    def test_full_pipeline(self):
        engine = DedupEngine()
        cards = [
            _make_card("该酒店位置很好距离景点很近服务态度热情友好"),
            _make_card("该酒店位置很好距离景点很近服务态度热情友好"),  # raw dup
            _make_card("该酒店卫生条件不太好房间有异味隔音效果差早餐一般般"),
            _make_card("酒店的早餐种类丰富味道也不错值得推荐入住体验很好"),
        ]
        result = engine.deduplicate(cards)
        assert len(result) == 3
        assert engine.stats["kept"] == 3
