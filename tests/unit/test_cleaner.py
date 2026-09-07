"""文本清洗管线单元测试 (Phase H)"""

from __future__ import annotations

import pytest

from src.core.types import EvidenceDimension, EvidenceSentiment, SourceTier
from src.pipeline.evidence_card import EvidenceCard
from src.pipeline.text_cleaner import (
    CleanerConfig,
    TextCleaner,
    count_chinese_chars,
    normalize_width,
    normalize_whitespace,
    strip_html,
)


def _make_card(text: str = "该酒店位置很好距离景点很近服务态度热情友好") -> EvidenceCard:
    return EvidenceCard(
        hotel_uid="test123",
        hotel_name="测试酒店",
        city="杭州",
        source_tier=SourceTier.SEARCH_API,
        source_platform="test",
        source_url="https://example.com",
        evidence_text=text,
        dimension=[EvidenceDimension.LOCATION],
        sentiment=EvidenceSentiment.POSITIVE,
    )


class TestStripHtml:
    def test_removes_tags(self):
        assert strip_html("<p>hello</p>") == "hello"

    def test_removes_nested_tags(self):
        assert strip_html("<div><span>text</span></div>") == "text"

    def test_removes_entities(self):
        assert strip_html("a&amp;b") == "ab"

    def test_plain_text_unchanged(self):
        assert strip_html("plain text") == "plain text"


class TestNormalizeWidth:
    def test_fullwidth_to_halfwidth(self):
        assert normalize_width("Ｈｅｌｌｏ") == "Hello"

    def test_fullwidth_number(self):
        assert normalize_width("１２３") == "123"

    def test_fullwidth_space(self):
        assert normalize_width("　") == " "

    def test_chinese_unchanged(self):
        assert normalize_width("酒店评价") == "酒店评价"


class TestNormalizeWhitespace:
    def test_multiple_spaces(self):
        assert normalize_whitespace("a   b") == "a b"

    def test_tabs_and_newlines(self):
        assert normalize_whitespace("a\t\nb") == "a b"

    def test_leading_trailing(self):
        assert normalize_whitespace("  hello  ") == "hello"


class TestCountChineseChars:
    def test_pure_chinese(self):
        assert count_chinese_chars("酒店很好") == 4

    def test_mixed(self):
        assert count_chinese_chars("酒店WiFi很好") == 4

    def test_no_chinese(self):
        assert count_chinese_chars("hello world") == 0


class TestTextCleaner:
    def test_pass_valid_evidence(self):
        cleaner = TextCleaner()
        card = _make_card()
        result = cleaner.clean_evidence(card)
        assert result is not None
        assert result.evidence_text

    def test_filter_short_text(self):
        cleaner = TextCleaner()
        card = _make_card("好评")  # only 2 chars
        result = cleaner.clean_evidence(card)
        assert result is None

    def test_filter_ad_text(self):
        cleaner = TextCleaner()
        card = _make_card("这家酒店不错加微信可以领取优惠券赶紧来吧朋友们")
        result = cleaner.clean_evidence(card)
        assert result is None

    def test_filter_template_text(self):
        cleaner = TextCleaner()
        card = _make_card("好评返现五星好评非常满意下次还来推荐推荐值得推荐")
        result = cleaner.clean_evidence(card)
        assert result is None

    def test_html_cleaned(self):
        cleaner = TextCleaner()
        card = _make_card("<p>该酒店位置不错距离地铁站步行只需五分钟非常方便推荐入住</p>")
        result = cleaner.clean_evidence(card)
        assert result is not None
        assert "<p>" not in result.evidence_text

    def test_batch_clean(self):
        cleaner = TextCleaner()
        cards = [
            _make_card("该酒店位置很好距离景点很近服务态度热情友好环境优美"),
            _make_card("好评"),
            _make_card("加微信领优惠券这家酒店位置不错距离地铁站很近方便出行"),
            _make_card("该酒店卫生条件不太好房间有异味隔音效果也一般建议改进"),
        ]
        cleaned = cleaner.clean_batch(cards)
        assert len(cleaned) == 2
        stats = cleaner.stats
        assert stats["passed"] == 2
        assert stats["filtered_short"] == 1
        assert stats["filtered_ad"] == 1

    def test_custom_config(self):
        config = CleanerConfig(
            min_chinese_chars=5,
            ad_keywords=["广告"],
        )
        cleaner = TextCleaner(config)
        card = _make_card("测试文本五个字符以上")
        result = cleaner.clean_evidence(card)
        assert result is not None

    def test_hashes_recomputed_after_clean(self):
        cleaner = TextCleaner()
        card = _make_card("<b>该酒店位置很好距离景点很近服务态度热情友好</b>")
        card.compute_hashes()
        old_hash = card.canonical_hash
        result = cleaner.clean_evidence(card)
        assert result is not None
        assert result.canonical_hash != ""
