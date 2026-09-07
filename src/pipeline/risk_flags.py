"""风险标签检测器 (Phase H)

检测 9 种风险标签：
- source_missing_url: 缺失来源链接
- source_single_platform: 某酒店证据 80%+ 来自同一平台
- evidence_count_low: 有效证据少于 8 条
- stale_data: 近 365 天内证据比例不足
- suspected_template: 高相似短句占比过高
- recent_negative_spike: 近 90 天负面占比明显高于历史
- conflicting_evidence: 同维度正负结论冲突明显
- manual_only: 主要依赖人工核验，缺少独立来源印证
- upload_unverified: 来自用户上传但无充分声明或证据链
"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from src.core.types import SourceTier
from src.pipeline.evidence_card import EvidenceCard

logger = logging.getLogger(__name__)

# ── 阈值常量 ─────────────────────────────────────────────────────────────────

MIN_EVIDENCE_COUNT = 8
STALE_THRESHOLD_DAYS = 365
STALE_MIN_RATIO = 0.50  # 近 365 天内证据至少占 50%
SINGLE_PLATFORM_RATIO = 0.80
TEMPLATE_SIMILARITY_RATIO = 0.30  # 模板句占比超过 30%
NEGATIVE_SPIKE_RATIO = 0.50  # 近 90 天负面占比超 50% 视为异常
MANUAL_ONLY_RATIO = 0.80  # 人工核验来源超 80%


# ── 证据级检测 ────────────────────────────────────────────────────────────────


def detect_evidence_flags(card: EvidenceCard) -> list[str]:
    """检测单条证据的风险标签"""
    flags: list[str] = []

    # source_missing_url
    if not card.source_url or not card.source_url.strip():
        flags.append("source_missing_url")

    # upload_unverified
    if card.source_tier == SourceTier.USER_UPLOAD:
        if not card.source_decl or len(card.source_decl.strip()) < 10:
            flags.append("upload_unverified")

    return flags


# ── 酒店级检测 ────────────────────────────────────────────────────────────────


def detect_hotel_flags(
    cards: list[EvidenceCard],
    now: datetime | None = None,
) -> list[str]:
    """检测某酒店所有证据的酒店级风险标签

    Args:
        cards: 某酒店的所有证据卡
        now: 参考时间（默认当前时间）

    Returns:
        酒店级风险标签列表
    """
    if not cards:
        return ["evidence_count_low"]

    ref = now or datetime.now()
    flags: list[str] = []

    # evidence_count_low
    if len(cards) < MIN_EVIDENCE_COUNT:
        flags.append("evidence_count_low")

    # source_single_platform
    platform_counts = Counter(c.source_platform for c in cards)
    total = len(cards)
    for platform, count in platform_counts.items():
        if count / total >= SINGLE_PLATFORM_RATIO:
            flags.append("source_single_platform")
            break

    # stale_data
    recent_count = sum(
        1 for c in cards
        if (ref - c.collected_at).days <= STALE_THRESHOLD_DAYS
    )
    if total > 0 and recent_count / total < STALE_MIN_RATIO:
        flags.append("stale_data")

    # suspected_template — 基于 canonical_hash 重复率
    hash_counts = Counter(c.canonical_hash for c in cards if c.canonical_hash)
    duplicate_count = sum(1 for h, cnt in hash_counts.items() if cnt > 1)
    if total > 0 and duplicate_count / total >= TEMPLATE_SIMILARITY_RATIO:
        flags.append("suspected_template")

    # recent_negative_spike
    recent_90 = [c for c in cards if (ref - c.collected_at).days <= 90]
    if len(recent_90) >= 5:  # 需要足够样本
        neg_ratio = sum(
            1 for c in recent_90 if c.sentiment.value == "negative"
        ) / len(recent_90)
        if neg_ratio >= NEGATIVE_SPIKE_RATIO:
            flags.append("recent_negative_spike")

    # conflicting_evidence — 同维度正负冲突
    dim_sentiments: dict[str, list[str]] = defaultdict(list)
    for card in cards:
        for dim in card.dimension:
            dim_sentiments[dim.value].append(card.sentiment.value)

    for dim, sents in dim_sentiments.items():
        pos_count = sents.count("positive")
        neg_count = sents.count("negative")
        total_dim = len(sents)
        if total_dim >= 4 and pos_count >= 2 and neg_count >= 2:
            # 正负各占 30%+ 视为冲突
            if pos_count / total_dim >= 0.30 and neg_count / total_dim >= 0.30:
                flags.append("conflicting_evidence")
                break

    # manual_only
    manual_count = sum(
        1 for c in cards
        if c.source_tier == SourceTier.MANUAL_VERIFICATION
    )
    if total > 0 and manual_count / total >= MANUAL_ONLY_RATIO:
        flags.append("manual_only")

    return flags


# ── 批量处理 ─────────────────────────────────────────────────────────────────


def apply_evidence_flags(cards: list[EvidenceCard]) -> list[EvidenceCard]:
    """批量检测并设置证据级风险标签"""
    for card in cards:
        evidence_flags = detect_evidence_flags(card)
        # 合并（不覆盖已有的标签）
        existing = set(card.risk_flags)
        for f in evidence_flags:
            if f not in existing:
                card.risk_flags.append(f)
    return cards


def apply_hotel_flags(cards: list[EvidenceCard]) -> list[EvidenceCard]:
    """批量检测酒店级风险标签，并写入该酒店所有证据卡"""
    groups: dict[str, list[EvidenceCard]] = defaultdict(list)
    for card in cards:
        groups[card.hotel_uid].append(card)

    for hotel_uid, group in groups.items():
        hotel_flags = detect_hotel_flags(group)
        for card in group:
            existing = set(card.risk_flags)
            for f in hotel_flags:
                if f not in existing:
                    card.risk_flags.append(f)

    total_flags = sum(len(c.risk_flags) for c in cards)
    logger.info(
        "Risk flags applied: %d cards, %d total flags across %d hotels",
        len(cards),
        total_flags,
        len(groups),
    )
    return cards
