"""按评价维度计算证据时间衰减与有效权重。"""

from __future__ import annotations

import math
from datetime import datetime

from src.core.types import EvidenceDimension
from src.pipeline.evidence_card import EvidenceCard


def _naive(value: datetime) -> datetime:
    return value.replace(tzinfo=None) if value.tzinfo is not None else value


def time_decay(
    card: EvidenceCard,
    dimension: EvidenceDimension,
    *,
    snapshot_time: datetime,
    half_life_days: dict[str, int],
    unknown_time_weight: float = 0.35,
) -> float:
    if card.event_time is None:
        # 采集时间只用于未知事件时间证据的治理衰减，不冒充 event_time。
        collected_age = max(
            0.0,
            (_naive(snapshot_time) - _naive(card.collected_at)).total_seconds() / 86400,
        )
        governance_half_life = max(1, half_life_days.get(dimension.value, 180))
        return unknown_time_weight * math.exp(-math.log(2) * collected_age / governance_half_life)
    age_days = max(0.0, (_naive(snapshot_time) - _naive(card.event_time)).total_seconds() / 86400)
    half_life = max(1, half_life_days.get(dimension.value, 180))
    return math.exp(-math.log(2) * age_days / half_life)


def effective_weight(
    card: EvidenceCard,
    dimension: EvidenceDimension,
    *,
    snapshot_time: datetime,
    half_life_days: dict[str, int],
) -> float:
    if card.identity_confidence < 0.6:
        return 0.0
    return (
        card.confidence
        * card.time_confidence
        * card.identity_confidence
        * card.anti_spam_score
        * time_decay(
            card,
            dimension,
            snapshot_time=snapshot_time,
            half_life_days=half_life_days,
        )
    )
