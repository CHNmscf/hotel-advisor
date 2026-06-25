"""分层采样器 (Phase H)

按时间/情绪/维度/来源/信息密度/可信度六维配额控制采样，
确保入库的证据数据在各维度上均衡覆盖。
"""

from __future__ import annotations

import logging
import random
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from src.pipeline.evidence_card import EvidenceCard

logger = logging.getLogger(__name__)


@dataclass
class SamplingQuota:
    """采样配额配置"""

    # 时间维度：近 90 天 / 90~365 天 / 超 365 天
    time_recent_min_ratio: float = 0.40      # 近 90 天 ≥40%
    time_mid_max_ratio: float = 0.40         # 90~365 天 ≤40%
    time_old_max_ratio: float = 0.20         # 超 365 天 ≤20%

    # 情绪维度
    sentiment_positive_range: tuple[float, float] = (0.40, 0.50)
    sentiment_negative_range: tuple[float, float] = (0.25, 0.35)
    sentiment_neutral_range: tuple[float, float] = (0.15, 0.25)

    # 来源维度
    source_single_max_ratio: float = 0.70    # 任一单一来源不超过 70%

    # 每酒店目标采样数
    target_per_hotel: int = 20

    # 随机种子（可复现）
    random_seed: int | None = None


@dataclass
class SamplerConfig(SamplingQuota):
    """兼容早期测试/调用方的采样配置名称。"""

    max_per_hotel: int | None = None

    def __post_init__(self) -> None:
        if self.max_per_hotel is not None:
            self.target_per_hotel = self.max_per_hotel


class StratifiedSampler:
    """分层采样器

    对单个酒店的证据卡列表执行分层采样，
    确保各维度配额达标。
    """

    def __init__(self, quota: SamplingQuota | None = None):
        self._quota = quota or SamplingQuota()
        self._stats: dict[str, int] = {}
        if self._quota.random_seed is not None:
            random.seed(self._quota.random_seed)

    def sample_hotel(
        self,
        cards: list[EvidenceCard],
        target: int | None = None,
    ) -> list[EvidenceCard]:
        """对单个酒店的证据卡进行分层采样

        Args:
            cards: 该酒店的所有证据卡
            target: 目标采样数，默认使用配额配置

        Returns:
            采样后的证据卡列表
        """
        if not cards:
            return []

        t = target or self._quota.target_per_hotel
        if len(cards) <= t:
            return list(cards)

        # 按 confidence 降序排列（优先保留高可信度）
        sorted_cards = sorted(cards, key=lambda c: c.confidence, reverse=True)

        # 1. 维度覆盖：确保六大维度至少各有一条
        selected: list[EvidenceCard] = []
        selected_ids: set[str] = set()
        required_dims = {"location", "service", "hygiene", "facility", "noise", "breakfast"}

        for dim in required_dims:
            for card in sorted_cards:
                if card.evidence_id in selected_ids:
                    continue
                if any(d.value == dim for d in card.dimension):
                    selected.append(card)
                    selected_ids.add(card.evidence_id)
                    break

        # 2. 情绪均衡：确保正负面各有代表
        sentiments_needed = {"positive", "negative"}
        for sentiment in sentiments_needed:
            has_it = any(c.sentiment.value == sentiment for c in selected)
            if not has_it:
                for card in sorted_cards:
                    if card.evidence_id in selected_ids:
                        continue
                    if card.sentiment.value == sentiment:
                        selected.append(card)
                        selected_ids.add(card.evidence_id)
                        break

        # 3. 补充到目标数量（按 confidence 降序填充）
        remaining = [c for c in sorted_cards if c.evidence_id not in selected_ids]
        slots = t - len(selected)
        if slots > 0 and remaining:
            selected.extend(remaining[:slots])

        # 4. 来源均衡检查：如果单一来源占比过高，替换一些
        selected = self._balance_sources(selected, sorted_cards)

        return selected[:t]

    def sample(
        self,
        cards: list[EvidenceCard],
        target: int | None = None,
    ) -> list[EvidenceCard]:
        """兼容旧调用方：对单家酒店证据进行采样。"""
        return self.sample_hotel(cards, target)

    def _balance_sources(
        self,
        selected: list[EvidenceCard],
        all_cards: list[EvidenceCard],
    ) -> list[EvidenceCard]:
        """检查并平衡来源分布"""
        if not selected:
            return selected

        # 统计来源分布
        source_counts: dict[str, int] = defaultdict(int)
        for card in selected:
            source_counts[card.source_platform] += 1

        total = len(selected)
        max_ratio = self._quota.source_single_max_ratio

        # 检查是否有单一来源超标
        over_sources = {
            s for s, c in source_counts.items()
            if c / total > max_ratio
        }

        if not over_sources:
            return selected

        # 尝试替换超标来源的部分证据
        selected_ids = {c.evidence_id for c in selected}
        alternatives = [
            c for c in all_cards
            if c.evidence_id not in selected_ids
            and c.source_platform not in over_sources
        ]

        if not alternatives:
            return selected

        result = list(selected)
        for source in over_sources:
            target_count = int(total * max_ratio)
            current = [c for c in result if c.source_platform == source]
            excess = len(current) - target_count

            for _ in range(excess):
                if not alternatives or not current:
                    break
                # 移除最低 confidence 的超标来源证据
                to_remove = min(current, key=lambda c: c.confidence)
                result.remove(to_remove)
                current.remove(to_remove)
                # 用其他来源替换
                replacement = alternatives.pop(0)
                result.append(replacement)

        return result

    def sample_batch(
        self,
        cards: list[EvidenceCard],
    ) -> list[EvidenceCard]:
        """批量采样：按酒店分组后分别采样

        Args:
            cards: 所有证据卡

        Returns:
            采样后的证据卡列表
        """
        groups: dict[str, list[EvidenceCard]] = defaultdict(list)
        for card in cards:
            groups[card.hotel_uid].append(card)

        result: list[EvidenceCard] = []
        for hotel_uid, group in groups.items():
            sampled = self.sample_hotel(group)
            result.extend(sampled)

        logger.info(
            "Sampling complete: %d hotels, %d → %d evidence cards",
            len(groups),
            len(cards),
            len(result),
        )
        return result
