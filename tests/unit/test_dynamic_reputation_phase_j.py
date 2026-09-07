from datetime import datetime, timedelta

from src.core.types import EvidenceDimension, EvidenceSentiment, SourceTier, Trend
from src.pipeline.evidence_card import EvidenceCard
from src.reputation.dimension_scorer import ReputationEngine
from src.reputation.recovery_policy import apply_recovery_limit

NOW = datetime(2026, 8, 19, 12)


def card(*, days: int, platform: str, sentiment_score: float, severity: float = 0.8):
    return EvidenceCard(
        hotel_uid="hotel_nc_001",
        hotel_name="南昌测试酒店",
        city="南昌",
        source_tier=SourceTier.SEARCH_API,
        source_platform=platform,
        source_url=f"https://example.com/{platform}/{days}",
        evidence_text="住客明确描述了客房卫生与维护状态，信息可以交叉核验",
        dimension=[EvidenceDimension.HYGIENE],
        sentiment=(
            EvidenceSentiment.POSITIVE if sentiment_score > 0 else EvidenceSentiment.NEGATIVE
        ),
        sentiment_score=sentiment_score,
        severity=severity,
        confidence=0.9,
        identity_confidence=0.95,
        anti_spam_score=0.95,
        event_time=NOW - timedelta(days=days),
        time_confidence=0.95,
    )


def test_recent_cross_source_critical_hygiene_issue_is_visible():
    cards = [
        card(days=4, platform="ctrip", sentiment_score=-0.95, severity=0.95),
        card(days=8, platform="meituan", sentiment_score=-0.9, severity=0.9),
        card(days=120, platform="ctrip", sentiment_score=0.8),
    ]
    snapshot = ReputationEngine().score_dimension(
        "hotel_nc_001", EvidenceDimension.HYGIENE, cards, now=NOW
    )
    assert "critical_recent_issue" in snapshot.risk_flags
    assert snapshot.score is not None and snapshot.score < 50
    assert snapshot.evidence_ids


def test_improvement_is_time_limited_instead_of_permanently_blocked():
    engine = ReputationEngine()
    previous = engine.score_dimension(
        "hotel_nc_001",
        EvidenceDimension.HYGIENE,
        [card(days=1, platform="ctrip", sentiment_score=-0.8)],
        now=NOW - timedelta(days=14),
    )
    previous.score = 40
    recovered = apply_recovery_limit(
        80,
        previous,
        now=NOW,
        trend=Trend.IMPROVING,
        max_points_per_week=5,
    )
    assert recovered == 50


def test_unknown_time_has_lower_effective_influence_than_recent_event():
    recent = card(days=2, platform="ctrip", sentiment_score=0.8)
    unknown = recent.model_copy(update={"event_time": None, "time_confidence": 0.2})
    recent_score = ReputationEngine().score_dimension(
        "hotel_nc_001", EvidenceDimension.HYGIENE, [recent], now=NOW
    )
    unknown_score = ReputationEngine().score_dimension(
        "hotel_nc_001", EvidenceDimension.HYGIENE, [unknown], now=NOW
    )
    assert recent_score.raw_score > unknown_score.raw_score
