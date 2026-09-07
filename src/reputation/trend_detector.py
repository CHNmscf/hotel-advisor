"""近期窗口与历史基线趋势检测。"""

from __future__ import annotations

from datetime import datetime

from src.core.types import EvidenceDimension, Trend
from src.pipeline.evidence_card import EvidenceCard
from src.reputation.time_weight import effective_weight


def _naive(value: datetime) -> datetime:
    return value.replace(tzinfo=None) if value.tzinfo is not None else value


def _window_score(
    cards: list[EvidenceCard],
    dimension: EvidenceDimension,
    *,
    now: datetime,
    half_life_days: dict[str, int],
) -> float | None:
    weighted = []
    for card in cards:
        weight = effective_weight(
            card,
            dimension,
            snapshot_time=now,
            half_life_days=half_life_days,
        )
        if weight > 0:
            weighted.append((weight, card.sentiment_score * max(0.25, card.severity)))
    if not weighted:
        return None
    return max(
        0.0, min(100.0, 50 + 50 * sum(w * s for w, s in weighted) / sum(w for w, _ in weighted))
    )


def detect_trend(
    cards: list[EvidenceCard],
    dimension: EvidenceDimension,
    *,
    now: datetime,
    recent_window_days: int,
    baseline_window_days: int,
    half_life_days: dict[str, int],
) -> tuple[Trend, float | None]:
    dated = [card for card in cards if card.event_time is not None]
    recent: list[EvidenceCard] = []
    baseline: list[EvidenceCard] = []
    for card in dated:
        age = (_naive(now) - _naive(card.event_time)).total_seconds() / 86400
        if 0 <= age <= recent_window_days:
            recent.append(card)
        elif recent_window_days < age <= baseline_window_days:
            baseline.append(card)

    if len(recent) < 5 or len({c.source_platform for c in recent}) < 2 or not baseline:
        return Trend.UNCERTAIN, None

    recent_score = _window_score(recent, dimension, now=now, half_life_days=half_life_days)
    baseline_score = _window_score(baseline, dimension, now=now, half_life_days=half_life_days)
    if recent_score is None or baseline_score is None:
        return Trend.UNCERTAIN, None

    delta = round(recent_score - baseline_score, 2)
    recent_negative = sum(1 for c in recent if c.sentiment_score < 0) / len(recent)
    baseline_negative = sum(1 for c in baseline if c.sentiment_score < 0) / len(baseline)
    if delta >= 8 and recent_negative <= baseline_negative * 0.8:
        return Trend.IMPROVING, delta
    if delta <= -8 or recent_negative >= min(1.0, baseline_negative + 0.2):
        return Trend.DETERIORATING, delta
    return Trend.STABLE, delta
