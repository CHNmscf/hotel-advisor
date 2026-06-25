"""三级去重引擎 (Phase H)

三级去重策略：
1. raw_hash 精确去重 — 原始文本完全相同
2. canonical_hash 规范化去重 — 标准化后文本相同
3. 语义近重复去重 — 基于 Jaccard 相似度的近重复检测
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass

from src.pipeline.evidence_card import EvidenceCard

logger = logging.getLogger(__name__)


@dataclass
class DedupConfig:
    """去重器配置"""

    enable_raw_hash: bool = True
    enable_canonical_hash: bool = True
    enable_semantic_dedup: bool = True
    semantic_similarity_threshold: float = 0.75
    # 语义去重的 n-gram 大小
    ngram_size: int = 2


def _extract_ngrams(text: str, n: int = 2) -> set[str]:
    """提取文本的 n-gram 集合（中文字符 bigram）"""
    # 只保留中文字符
    chars = [c for c in text if "\u4e00" <= c <= "\u9fff"]
    if len(chars) < n:
        return set(chars)
    return {
        "".join(chars[i : i + n])
        for i in range(len(chars) - n + 1)
    }


def _jaccard_similarity(set_a: set[str], set_b: set[str]) -> float:
    """计算两个集合的 Jaccard 相似度"""
    if not set_a or not set_b:
        return 0.0
    intersection = len(set_a & set_b)
    union = len(set_a | set_b)
    return intersection / union if union > 0 else 0.0


class DedupEngine:
    """三级去重引擎"""

    def __init__(self, config: DedupConfig | None = None):
        self._config = config or DedupConfig()
        self._stats = {
            "total": 0,
            "kept": 0,
            "dedup_raw": 0,
            "dedup_canonical": 0,
            "dedup_semantic": 0,
        }

    def deduplicate(self, cards: list[EvidenceCard]) -> list[EvidenceCard]:
        """对证据卡列表执行三级去重

        Args:
            cards: 待去重的证据卡列表

        Returns:
            去重后的证据卡列表
        """
        self._stats["total"] = len(cards)

        # 确保所有卡片都计算了哈希
        for card in cards:
            if not card.raw_hash or not card.canonical_hash:
                card.compute_hashes()

        # 第一级：raw_hash 精确去重
        if self._config.enable_raw_hash:
            cards = self._dedup_by_hash(cards, hash_field="raw_hash", stat_key="dedup_raw")

        # 第二级：canonical_hash 规范化去重
        if self._config.enable_canonical_hash:
            cards = self._dedup_by_hash(cards, hash_field="canonical_hash", stat_key="dedup_canonical")

        # 第三级：语义近重复去重
        if self._config.enable_semantic_dedup:
            cards = self._dedup_semantic(cards)

        self._stats["kept"] = len(cards)

        logger.info(
            "Dedup complete: %d → %d (raw=%d, canonical=%d, semantic=%d)",
            self._stats["total"],
            self._stats["kept"],
            self._stats["dedup_raw"],
            self._stats["dedup_canonical"],
            self._stats["dedup_semantic"],
        )

        return cards

    def _dedup_by_hash(
        self,
        cards: list[EvidenceCard],
        hash_field: str,
        stat_key: str,
    ) -> list[EvidenceCard]:
        """基于哈希字段去重"""
        seen: set[str] = set()
        result: list[EvidenceCard] = []
        removed = 0

        for card in cards:
            h = getattr(card, hash_field, "")
            if h and h in seen:
                removed += 1
                continue
            if h:
                seen.add(h)
            result.append(card)

        self._stats[stat_key] = removed
        return result

    def _dedup_semantic(self, cards: list[EvidenceCard]) -> list[EvidenceCard]:
        """基于 Jaccard n-gram 相似度的近重复去重

        按酒店分组，同一酒店内检测近重复。
        保留 confidence 更高的证据卡。
        """
        # 按 hotel_uid 分组
        groups: dict[str, list[EvidenceCard]] = defaultdict(list)
        for card in cards:
            groups[card.hotel_uid].append(card)

        result: list[EvidenceCard] = []
        removed = 0

        for hotel_uid, group in groups.items():
            # 按 confidence 降序，优先保留高置信度
            group.sort(key=lambda c: c.confidence, reverse=True)

            kept_ngrams: list[set[str]] = []
            for card in group:
                ngrams = _extract_ngrams(card.evidence_text, self._config.ngram_size)

                is_duplicate = False
                for existing in kept_ngrams:
                    sim = _jaccard_similarity(ngrams, existing)
                    if sim >= self._config.semantic_similarity_threshold:
                        is_duplicate = True
                        break

                if is_duplicate:
                    removed += 1
                else:
                    kept_ngrams.append(ngrams)
                    result.append(card)

        self._stats["dedup_semantic"] = removed
        return result

    @property
    def stats(self) -> dict[str, int]:
        """返回去重统计信息"""
        return dict(self._stats)

    def reset_stats(self) -> None:
        """重置统计信息"""
        self._stats = {
            "total": 0, "kept": 0,
            "dedup_raw": 0, "dedup_canonical": 0, "dedup_semantic": 0,
        }
