"""置信度打分器 (Phase H)

两级打分体系：
1. 证据级 confidence — 六因子加权
2. 酒店级 review_confidence — 五因子加权
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from src.core.types import SourceTier
from src.pipeline.evidence_card import EvidenceCard
from src.pipeline.text_cleaner import count_chinese_chars

logger = logging.getLogger(__name__)


# ── 来源可靠性基准 ────────────────────────────────────────────────────────────

SOURCE_RELIABILITY: dict[str, float] = {
    SourceTier.LICENSED.value: 0.95,
    SourceTier.MANUAL_VERIFICATION.value: 0.75,
    SourceTier.SEARCH_API.value: 0.70,
    SourceTier.PUBLIC_GUIDE.value: 0.65,
    SourceTier.USER_UPLOAD.value: 0.50,
}


# ── 证据级 confidence 六因子 ──────────────────────────────────────────────────

# confidence = 0.25×source_reliability + 0.20×recency_score + 0.15×detail_score
#            + 0.15×cross_source_score + 0.15×anti_spam_score + 0.10×metadata_complete_score

WEIGHT_SOURCE = 0.25
WEIGHT_RECENCY = 0.20
WEIGHT_DETAIL = 0.15
WEIGHT_CROSS_SOURCE = 0.15
WEIGHT_ANTI_SPAM = 0.15
WEIGHT_METADATA = 0.10


def _source_reliability_score(card: EvidenceCard) -> float:
    """来源可靠性分数"""
    return SOURCE_RELIABILITY.get(card.source_tier.value, 0.50)


def _recency_score(card: EvidenceCard, now: datetime | None = None) -> float:
    """按事件时间计算时效；未知时间固定低分，采集时间不代替事件时间。"""
    if card.event_time is None:
        return 0.4
    ref = now or datetime.now()
    event_time = card.event_time
    if event_time.tzinfo is not None and ref.tzinfo is None:
        event_time = event_time.replace(tzinfo=None)
    elif event_time.tzinfo is None and ref.tzinfo is not None:
        ref = ref.replace(tzinfo=None)
    age = ref - event_time

    if age <= timedelta(days=90):
        return 1.0
    elif age <= timedelta(days=180):
        return 0.8
    elif age <= timedelta(days=365):
        return 0.5
    else:
        return 0.3


def _detail_score(card: EvidenceCard) -> float:
    """信息密度分数：基于汉字数量和维度覆盖"""
    cn_chars = count_chinese_chars(card.evidence_text)

    # 汉字数贡献（25~90 汉字最佳）
    if cn_chars < 15:
        char_score = 0.2
    elif cn_chars < 25:
        char_score = 0.5
    elif cn_chars <= 90:
        char_score = 1.0
    else:
        char_score = 0.8  # 过长可能有噪声

    # 维度覆盖贡献
    dim_count = len(card.dimension)
    if dim_count == 0:
        dim_score = 0.3
    elif dim_count == 1:
        dim_score = 0.7
    else:
        dim_score = 1.0

    return 0.6 * char_score + 0.4 * dim_score


def _cross_source_score(
    card: EvidenceCard,
    all_cards: list[EvidenceCard],
) -> float:
    """多源交叉验证分数：同一酒店来自不同平台的证据越多分越高"""
    same_hotel = [c for c in all_cards if c.hotel_uid == card.hotel_uid]
    platforms = {c.source_platform for c in same_hotel}
    n = len(platforms)
    if n <= 1:
        return 0.3
    elif n == 2:
        return 0.6
    elif n == 3:
        return 0.8
    else:
        return 1.0


def _anti_spam_score(card: EvidenceCard) -> float:
    """反垃圾分数：基于文本特征判断是否为刷评

    简单启发式：
    - 纯好评模板词 → 低分
    - 有具体细节（数字、具体描述） → 高分
    """
    text = card.evidence_text

    # 检查是否有具体数字（房间号、距离、价格等）
    import re
    has_numbers = bool(re.search(r"\d+", text))

    # 检查文本多样性（不同字符比例）
    unique_chars = len(set(text))
    total_chars = len(text)
    diversity = unique_chars / total_chars if total_chars > 0 else 0

    score = 0.5
    if has_numbers:
        score += 0.2
    if diversity > 0.4:
        score += 0.2
    if len(card.dimension) > 0:
        score += 0.1

    return min(1.0, score, card.anti_spam_score)


def _metadata_complete_score(card: EvidenceCard) -> float:
    """元数据完整度分数"""
    score = 0.0
    if card.source_url:
        score += 0.3
    if card.source_decl:
        score += 0.1
    if card.dimension:
        score += 0.2
    if card.review_time_hint:
        score += 0.1
    if card.city:
        score += 0.1
    if card.district:
        score += 0.1
    if card.canonical_hash:
        score += 0.1
    return min(1.0, score)


def compute_evidence_confidence(
    card: EvidenceCard,
    all_cards: list[EvidenceCard] | None = None,
    now: datetime | None = None,
) -> float:
    """计算证据级 confidence（六因子加权）

    Args:
        card: 待打分的证据卡
        all_cards: 同批次所有证据卡（用于交叉验证）
        now: 参考时间（默认当前时间）

    Returns:
        confidence 分数 0.0~1.0
    """
    peers = all_cards or [card]

    s1 = _source_reliability_score(card)
    s2 = _recency_score(card, now)
    s3 = _detail_score(card)
    s4 = _cross_source_score(card, peers)
    s5 = _anti_spam_score(card)
    s6 = _metadata_complete_score(card)

    confidence = (
        WEIGHT_SOURCE * s1
        + WEIGHT_RECENCY * s2
        + WEIGHT_DETAIL * s3
        + WEIGHT_CROSS_SOURCE * s4
        + WEIGHT_ANTI_SPAM * s5
        + WEIGHT_METADATA * s6
    )
    return round(min(1.0, max(0.0, confidence)), 4)


def score_evidence_batch(
    cards: list[EvidenceCard],
    now: datetime | None = None,
) -> list[EvidenceCard]:
    """批量计算证据级 confidence

    Args:
        cards: 证据卡列表
        now: 参考时间

    Returns:
        更新了 confidence 字段的证据卡列表
    """
    for card in cards:
        card.confidence = compute_evidence_confidence(card, cards, now)
    return cards


# ── 酒店级 review_confidence 五因子 ──────────────────────────────────────────

# review_confidence = 0.35×avg_top_evidence_confidence + 0.20×evidence_count_score
#                   + 0.15×source_diversity_score + 0.15×recency_coverage_score
#                   + 0.15×(1 - spam_ratio)


def compute_hotel_review_confidence(
    cards: list[EvidenceCard],
) -> float:
    """计算酒店级 review_confidence（五因子加权）

    Args:
        cards: 某酒店的所有证据卡

    Returns:
        review_confidence 分数 0.0~1.0
    """
    if not cards:
        return 0.0

    # 1. avg_top_evidence_confidence（取 top 10 的平均）
    sorted_by_conf = sorted(cards, key=lambda c: c.confidence, reverse=True)
    top_n = sorted_by_conf[:10]
    avg_conf = sum(c.confidence for c in top_n) / len(top_n)

    # 2. evidence_count_score（8 条及格, 20 条满分）
    count = len(cards)
    if count < 3:
        count_score = 0.2
    elif count < 8:
        count_score = 0.5
    elif count < 20:
        count_score = 0.8
    else:
        count_score = 1.0

    # 3. source_diversity_score（来源平台多样性）
    platforms = {c.source_platform for c in cards}
    n_platforms = len(platforms)
    if n_platforms <= 1:
        diversity_score = 0.3
    elif n_platforms == 2:
        diversity_score = 0.6
    elif n_platforms == 3:
        diversity_score = 0.8
    else:
        diversity_score = 1.0

    # 4. recency_coverage_score（近 365 天有多少证据）
    now = datetime.now()
    recent_count = sum(
        1
        for c in cards
        if c.event_time is not None
        and 0 <= (now.replace(tzinfo=None) - c.event_time.replace(tzinfo=None)).days <= 365
    )
    recency_ratio = recent_count / count if count > 0 else 0
    recency_score = min(1.0, recency_ratio * 1.2)  # 略微放大

    # 5. 1 - spam_ratio（基于 risk_flags 中含模板嫌疑的比例）
    spam_count = sum(
        1 for c in cards
        if "suspected_template" in c.risk_flags
    )
    spam_ratio = spam_count / count if count > 0 else 0
    anti_spam = 1.0 - spam_ratio

    review_confidence = (
        0.35 * avg_conf
        + 0.20 * count_score
        + 0.15 * diversity_score
        + 0.15 * recency_score
        + 0.15 * anti_spam
    )
    return round(min(1.0, max(0.0, review_confidence)), 4)
