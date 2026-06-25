"""文本清洗管线 (Phase H)

对证据文本进行标准化处理：
- 去 HTML 标签
- 全半角统一
- 酒店别名统一
- 广告/引流关键词过滤
- 短评过滤（<12 汉字）
- 模板句过滤
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from src.pipeline.evidence_card import EvidenceCard

logger = logging.getLogger(__name__)


@dataclass
class CleanerConfig:
    """清洗器配置"""

    min_chinese_chars: int = 12
    ad_keywords: list[str] = field(
        default_factory=lambda: [
            "加微信", "优惠券", "代理", "引流", "免费领", "扫码",
            "加好友", "私聊", "联系方式", "代订", "返现", "刷单",
        ]
    )
    template_phrases: list[str] = field(
        default_factory=lambda: [
            "好评返现", "五星好评", "下次还来", "非常满意",
            "好好好", "不错不错", "推荐推荐", "值得推荐",
        ]
    )
    # 酒店别名映射：{别名: 标准名}
    hotel_aliases: dict[str, str] = field(default_factory=dict)


# ── HTML 清理 ────────────────────────────────────────────────────────────────

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_HTML_ENTITY_RE = re.compile(r"&[a-zA-Z]+;|&#\d+;")


def strip_html(text: str) -> str:
    """去除 HTML 标签和实体"""
    text = _HTML_TAG_RE.sub("", text)
    text = _HTML_ENTITY_RE.sub("", text)
    return text.strip()


# ── 全半角统一 ────────────────────────────────────────────────────────────────


def normalize_width(text: str) -> str:
    """全角字符转半角（数字、字母、标点）"""
    result = []
    for char in text:
        code = ord(char)
        if 0xFF01 <= code <= 0xFF5E:
            result.append(chr(code - 0xFEE0))
        elif code == 0x3000:
            result.append(" ")
        else:
            result.append(char)
    return "".join(result)


# ── 空白标准化 ────────────────────────────────────────────────────────────────

_MULTI_SPACE_RE = re.compile(r"\s+")


def normalize_whitespace(text: str) -> str:
    """多个连续空白合并为单个空格"""
    return _MULTI_SPACE_RE.sub(" ", text).strip()


# ── 汉字计数 ─────────────────────────────────────────────────────────────────


def count_chinese_chars(text: str) -> int:
    """统计文本中的汉字数量"""
    return sum(1 for c in text if "\u4e00" <= c <= "\u9fff")


# ── 核心清洗类 ────────────────────────────────────────────────────────────────


class TextCleaner:
    """文本清洗管线"""

    def __init__(self, config: CleanerConfig | None = None):
        self._config = config or CleanerConfig()
        self._stats = {"total": 0, "passed": 0, "filtered_short": 0,
                        "filtered_ad": 0, "filtered_template": 0}

    def _normalize_text(self, text: str) -> str:
        """文本标准化：去HTML → 全半角统一 → 空白标准化"""
        text = strip_html(text)
        text = normalize_width(text)
        text = normalize_whitespace(text)
        return text

    def _apply_aliases(self, text: str) -> str:
        """酒店别名统一"""
        for alias, standard in self._config.hotel_aliases.items():
            text = text.replace(alias, standard)
        return text

    def _is_ad(self, text: str) -> bool:
        """检测广告/引流关键词"""
        lower = text.lower()
        return any(kw in lower for kw in self._config.ad_keywords)

    def _is_template(self, text: str) -> bool:
        """检测模板化短句"""
        lower = text.lower()
        return any(phrase in lower for phrase in self._config.template_phrases)

    def _is_too_short(self, text: str) -> bool:
        """检测短评（汉字数量不足）"""
        return count_chinese_chars(text) < self._config.min_chinese_chars

    def clean_text(self, text: str) -> str | None:
        """清洗单条文本

        Returns:
            清洗后的文本，如果被过滤则返回 None
        """
        text = self._normalize_text(text)
        text = self._apply_aliases(text)

        if not text:
            return None

        if self._is_too_short(text):
            return None

        if self._is_ad(text):
            return None

        if self._is_template(text):
            return None

        return text

    def clean_evidence(self, card: EvidenceCard) -> EvidenceCard | None:
        """清洗单条证据卡

        Returns:
            清洗后的证据卡，如果被过滤则返回 None
        """
        self._stats["total"] += 1

        cleaned_text = self._normalize_text(card.evidence_text)
        cleaned_text = self._apply_aliases(cleaned_text)

        if not cleaned_text:
            self._stats["filtered_short"] += 1
            return None

        if self._is_too_short(cleaned_text):
            self._stats["filtered_short"] += 1
            return None

        if self._is_ad(cleaned_text):
            self._stats["filtered_ad"] += 1
            return None

        if self._is_template(cleaned_text):
            self._stats["filtered_template"] += 1
            return None

        # 更新清洗后的文本
        card.evidence_text = cleaned_text
        card.compute_hashes()
        self._stats["passed"] += 1
        return card

    def clean_batch(self, cards: list[EvidenceCard]) -> list[EvidenceCard]:
        """批量清洗证据卡

        Returns:
            通过清洗的证据卡列表
        """
        cleaned = []
        for card in cards:
            result = self.clean_evidence(card)
            if result is not None:
                cleaned.append(result)

        logger.info(
            "Cleaning complete: %d/%d passed (short=%d, ad=%d, template=%d)",
            self._stats["passed"],
            self._stats["total"],
            self._stats["filtered_short"],
            self._stats["filtered_ad"],
            self._stats["filtered_template"],
        )
        return cleaned

    @property
    def stats(self) -> dict[str, int]:
        """返回清洗统计信息"""
        return dict(self._stats)

    def reset_stats(self) -> None:
        """重置统计信息"""
        self._stats = {"total": 0, "passed": 0, "filtered_short": 0,
                        "filtered_ad": 0, "filtered_template": 0}
