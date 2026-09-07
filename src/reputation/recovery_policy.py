"""严重风险闸门和改善恢复限速。"""

from __future__ import annotations

from datetime import datetime

from src.core.types import EvidenceDimension, HotelDimensionScoreSnapshot, Trend
from src.pipeline.evidence_card import EvidenceCard


def recent_critical_issue(
    cards: list[EvidenceCard],
    dimension: EvidenceDimension,
    *,
    now: datetime,
) -> bool:
    if dimension not in {EvidenceDimension.HYGIENE, EvidenceDimension.FACILITY}:
        return False
    matched: list[EvidenceCard] = []
    for card in cards:
        if card.event_time is None or card.sentiment_score >= 0 or card.severity < 0.8:
            continue
        event_time = (
            card.event_time.replace(tzinfo=None) if card.event_time.tzinfo else card.event_time
        )
        ref = now.replace(tzinfo=None) if now.tzinfo else now
        age = (ref - event_time).total_seconds() / 86400
        if 0 <= age <= 30:
            matched.append(card)
    return len(matched) >= 2 and len({card.source_platform for card in matched}) >= 2


def apply_recovery_limit(
    target_score: float,
    previous: HotelDimensionScoreSnapshot | None,
    *,
    now: datetime,
    trend: Trend,
    max_points_per_week: float,
) -> float:
    if not previous or previous.score is None or target_score <= previous.score:
        return target_score
    if trend is not Trend.IMPROVING:
        return previous.score
    ref = now.replace(tzinfo=None) if now.tzinfo else now
    previous_at = (
        previous.snapshot_at.replace(tzinfo=None)
        if previous.snapshot_at.tzinfo
        else previous.snapshot_at
    )
    elapsed_days = max(0.0, (ref - previous_at).total_seconds() / 86400)
    allowed = max_points_per_week * (elapsed_days / 7.0)
    return min(target_score, previous.score + allowed)
