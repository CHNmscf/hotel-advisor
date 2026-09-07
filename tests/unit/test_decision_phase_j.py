from src.core.types import (
    ConfidenceLevel,
    EvidenceDimension,
    Hotel,
    HotelDimensionScoreSnapshot,
    HotelReputationSnapshot,
    ParsedIntent,
    RecommendationDecision,
    Trend,
    VisualAssessment,
)
from src.decision.exploration import assign_slots
from src.decision.repository import DecisionRepository, QualitySnapshotRepository
from src.decision.scoring import personal_match_score
from src.decision.service import RecommendationDecisionService
from src.reputation.snapshot_repository import ReputationSnapshotRepository
from src.visual.repository import VisualAssessmentRepository


def repositories():
    return (
        ReputationSnapshotRepository(),
        VisualAssessmentRepository(),
        DecisionRepository(),
        QualitySnapshotRepository(),
    )


def reputation(hotel_id: str, score: float = 82):
    dimension = HotelDimensionScoreSnapshot(
        snapshot_id="ds-1",
        hotel_uid=hotel_id,
        dimension=EvidenceDimension.HYGIENE,
        score=score,
        confidence=0.9,
        effective_evidence_count=10,
        recent_evidence_count=8,
        dated_evidence_count=9,
        source_count=3,
    )
    return HotelReputationSnapshot(
        snapshot_id="rep-1",
        hotel_uid=hotel_id,
        dynamic_reputation_score=score,
        reputation_confidence=0.85,
        trend=Trend.STABLE,
        dimension_scores={"hygiene": dimension},
        top_positive_evidence_ids=["ev-1"],
    )


def visual(hotel_id: str):
    return VisualAssessment(
        assessment_id="va-1",
        hotel_uid=hotel_id,
        visual_quality_score=78,
        visual_preference_match=90,
        visual_confidence=0.8,
        scene_coverage=["room", "bathroom", "public_area"],
        image_ids=["img-1"],
    )


def test_decision_separates_quality_match_and_confidence_and_saves_trace():
    rep_repo, visual_repo, decision_repo, quality_repo = repositories()
    rep_repo.save(reputation("h1"))
    visual_repo.save(visual("h1"))
    service = RecommendationDecisionService(
        reputation_repository=rep_repo,
        visual_repository=visual_repo,
        decision_repository=decision_repo,
        quality_repository=quality_repo,
    )
    results = service.decide(
        [Hotel(id="h1", name="南昌测试酒店", city="南昌", tags=["商务", "含早餐"])],
        ParsedIntent(location="南昌", style_preference="现代简约", extra_requirements=["含早餐"]),
        request_id="q1",
        session_id="s1",
        user_id="anonymous-user",
    )
    assert len(results) == 1
    decision = results[0]
    assert decision.hotel_quality_score != decision.personal_match_score
    assert decision.raw_recommendation_score is not None
    assert decision.confidence_adjusted_score != decision.raw_recommendation_score
    assert decision.evidence_ids == ["ev-1"]
    assert decision_repo.get(decision.decision_id) is not None
    assert quality_repo.get(decision.quality_snapshot_id) is not None


def test_low_identity_hotel_never_enters_top_ten():
    rep_repo, visual_repo, decision_repo, quality_repo = repositories()
    service = RecommendationDecisionService(
        reputation_repository=rep_repo,
        visual_repository=visual_repo,
        decision_repository=decision_repo,
        quality_repository=quality_repo,
    )
    result = service.decide(
        [Hotel(id="unknown", name="疑似串店", city="南昌", identity_confidence=0.59)],
        ParsedIntent(location="南昌"),
    )
    assert result == []


def test_critical_recent_issue_never_enters_top_three():
    safe = [
        RecommendationDecision(
            decision_id=f"safe-{index}",
            hotel_uid=f"safe-{index}",
            recommendation_confidence=0.8,
            confidence_adjusted_score=80 - index,
            confidence_level=ConfidenceLevel.HIGH,
        )
        for index in range(3)
    ]
    risky = RecommendationDecision(
        decision_id="risky",
        hotel_uid="risky",
        recommendation_confidence=0.9,
        confidence_adjusted_score=99,
        confidence_level=ConfidenceLevel.HIGH,
        risk_flags=["critical_recent_issue"],
    )
    result = assign_slots([risky, *safe], top_k=10)
    risky_result = next(item for item in result if item.hotel_uid == "risky")
    assert risky_result.rank >= 4


def test_explicit_quiet_requirement_uses_reputation_evidence_not_missing_tags():
    snapshot = reputation("h1")
    noise = snapshot.dimension_scores["hygiene"].model_copy(
        update={"dimension": EvidenceDimension.NOISE, "score": 84}
    )
    snapshot.dimension_scores["noise"] = noise
    score, matched, unmatched = personal_match_score(
        Hotel(id="h1", name="南昌测试酒店", city="南昌"),
        ParsedIntent(location="南昌", extra_requirements=["安静"]),
        None,
        snapshot,
    )
    assert score >= 80
    assert "安静" in matched
    assert not unmatched
