"""动态信誉维度分、趋势和酒店级快照计算。"""

from __future__ import annotations

import uuid
from datetime import datetime

from src.core.settings import ReputationConfig, get_settings
from src.core.types import (
    ConfidenceLevel,
    EvidenceDimension,
    HotelDimensionScoreSnapshot,
    HotelReputationSnapshot,
    Trend,
)
from src.pipeline.evidence_card import EvidenceCard
from src.reputation.recovery_policy import apply_recovery_limit, recent_critical_issue
from src.reputation.time_weight import effective_weight
from src.reputation.trend_detector import detect_trend

DEFAULT_DIMENSION_WEIGHTS: dict[EvidenceDimension, float] = {
    EvidenceDimension.HYGIENE: 0.25,
    EvidenceDimension.SERVICE: 0.18,
    EvidenceDimension.FACILITY: 0.17,
    EvidenceDimension.NOISE: 0.15,
    EvidenceDimension.LOCATION: 0.12,
    EvidenceDimension.TRAFFIC: 0.05,
    EvidenceDimension.BREAKFAST: 0.04,
    EvidenceDimension.VALUE: 0.04,
}


def confidence_level(value: float) -> ConfidenceLevel:
    if value >= 0.75:
        return ConfidenceLevel.HIGH
    if value >= 0.50:
        return ConfidenceLevel.MEDIUM
    return ConfidenceLevel.LOW


class ReputationEngine:
    def __init__(self, config: ReputationConfig | None = None) -> None:
        self.config = config or get_settings().reputation

    def score_dimension(
        self,
        hotel_uid: str,
        dimension: EvidenceDimension,
        cards: list[EvidenceCard],
        *,
        now: datetime | None = None,
        previous: HotelDimensionScoreSnapshot | None = None,
    ) -> HotelDimensionScoreSnapshot:
        snapshot_at = now or datetime.now()
        eligible = [
            card
            for card in cards
            if dimension in card.dimension and card.identity_confidence >= 0.6
        ]
        weighted: list[tuple[EvidenceCard, float]] = []
        for card in eligible:
            weight = effective_weight(
                card,
                dimension,
                snapshot_time=snapshot_at,
                half_life_days=self.config.half_life_days,
            )
            if weight > 0:
                weighted.append((card, weight))

        if not weighted:
            return HotelDimensionScoreSnapshot(
                snapshot_id=str(uuid.uuid4()),
                hotel_uid=hotel_uid,
                dimension=dimension,
                score=None,
                raw_score=None,
                confidence=0.0,
                trend=Trend.UNCERTAIN,
                risk_flags=["insufficient_data"],
                snapshot_at=snapshot_at,
            )

        signal = sum(
            weight * card.sentiment_score * max(0.25, card.severity) for card, weight in weighted
        ) / (self.config.prior_weight + sum(weight for _, weight in weighted))
        raw_score = max(0.0, min(100.0, 50 + 50 * signal))

        trend, trend_delta = detect_trend(
            eligible,
            dimension,
            now=snapshot_at,
            recent_window_days=self.config.recent_window_days,
            baseline_window_days=self.config.baseline_window_days,
            half_life_days=self.config.half_life_days,
        )

        risks: list[str] = []
        target_score = raw_score
        if recent_critical_issue(eligible, dimension, now=snapshot_at):
            risks.append("critical_recent_issue")
            target_score = max(0.0, target_score - 15.0)

        score = apply_recovery_limit(
            target_score,
            previous,
            now=snapshot_at,
            trend=trend,
            max_points_per_week=self.config.max_recovery_points_per_week,
        )

        count_score = min(1.0, len(eligible) / 8)
        source_score = min(1.0, len({c.source_platform for c in eligible}) / 3)
        recent_count = sum(
            1
            for c in eligible
            if c.event_time is not None
            and 0
            <= (snapshot_at.replace(tzinfo=None) - c.event_time.replace(tzinfo=None)).days
            <= 90
        )
        recency_score = min(1.0, recent_count / 5)
        avg_confidence = sum(c.confidence for c in eligible) / len(eligible)
        time_coverage = sum(c.event_time is not None for c in eligible) / len(eligible)
        confidence = round(
            0.30 * count_score
            + 0.25 * source_score
            + 0.20 * recency_score
            + 0.15 * avg_confidence
            + 0.10 * time_coverage,
            4,
        )
        if len(eligible) < 8:
            risks.append("evidence_count_low")
        if source_score < 0.67:
            risks.append("source_single_platform")

        sorted_cards = sorted(weighted, key=lambda item: item[1], reverse=True)
        return HotelDimensionScoreSnapshot(
            snapshot_id=str(uuid.uuid4()),
            hotel_uid=hotel_uid,
            dimension=dimension,
            score=round(score, 2),
            raw_score=round(raw_score, 2),
            confidence=confidence,
            confidence_level=confidence_level(confidence),
            trend=trend,
            trend_delta=trend_delta,
            effective_evidence_count=len(eligible),
            recent_evidence_count=recent_count,
            dated_evidence_count=sum(c.event_time is not None for c in eligible),
            source_count=len({c.source_platform for c in eligible}),
            evidence_ids=[card.evidence_id for card, _ in sorted_cards[:20]],
            risk_flags=list(dict.fromkeys(risks)),
            snapshot_at=snapshot_at,
        )

    def build_snapshot(
        self,
        hotel_uid: str,
        cards: list[EvidenceCard],
        *,
        now: datetime | None = None,
        previous: HotelReputationSnapshot | None = None,
    ) -> HotelReputationSnapshot:
        snapshot_at = now or datetime.now()
        dimensions: dict[str, HotelDimensionScoreSnapshot] = {}
        for dimension in DEFAULT_DIMENSION_WEIGHTS:
            previous_dimension = (
                previous.dimension_scores.get(dimension.value) if previous else None
            )
            dimensions[dimension.value] = self.score_dimension(
                hotel_uid,
                dimension,
                cards,
                now=snapshot_at,
                previous=previous_dimension,
            )

        available = [
            (dimension, snapshot)
            for dimension, snapshot in dimensions.items()
            if snapshot.score is not None
        ]
        if available:
            total_weight = sum(
                DEFAULT_DIMENSION_WEIGHTS[EvidenceDimension(d)] for d, _ in available
            )
            reputation_score = (
                sum(
                    snapshot.score * DEFAULT_DIMENSION_WEIGHTS[EvidenceDimension(d)]
                    for d, snapshot in available
                )
                / total_weight
            )
            reputation_confidence = (
                sum(
                    snapshot.confidence * DEFAULT_DIMENSION_WEIGHTS[EvidenceDimension(d)]
                    for d, snapshot in available
                )
                / total_weight
            )
            if len(available) < 4:
                reputation_confidence = min(reputation_confidence, 0.49)
        else:
            reputation_score = None
            reputation_confidence = 0.0

        trends = {snapshot.trend for _, snapshot in available}
        if Trend.DETERIORATING in trends:
            overall_trend = Trend.DETERIORATING
        elif Trend.IMPROVING in trends:
            overall_trend = Trend.IMPROVING
        elif trends and trends <= {Trend.STABLE}:
            overall_trend = Trend.STABLE
        else:
            overall_trend = Trend.UNCERTAIN

        active_risks = list(
            dict.fromkeys(risk for _, snapshot in available for risk in snapshot.risk_flags)
        )
        positive = sorted(
            (c for c in cards if c.sentiment_score > 0),
            key=lambda c: c.confidence,
            reverse=True,
        )[:5]
        negative = sorted(
            (c for c in cards if c.sentiment_score < 0),
            key=lambda c: c.confidence * c.severity,
            reverse=True,
        )[:5]
        return HotelReputationSnapshot(
            snapshot_id=str(uuid.uuid4()),
            hotel_uid=hotel_uid,
            dynamic_reputation_score=(
                round(reputation_score, 2) if reputation_score is not None else None
            ),
            reputation_confidence=round(reputation_confidence, 4),
            trend=overall_trend,
            dimension_scores=dimensions,
            active_risks=active_risks,
            top_positive_evidence_ids=[c.evidence_id for c in positive],
            top_negative_evidence_ids=[c.evidence_id for c in negative],
            snapshot_at=snapshot_at,
        )
