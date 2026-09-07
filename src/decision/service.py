"""把信誉、视觉、意图和运行状态组合为可重放推荐决策。"""

from __future__ import annotations

import hashlib
import uuid

from src.constraints.models import EligibilityDecision
from src.core.settings import get_settings
from src.core.types import Hotel, ParsedIntent, RecommendationDecision, Trend
from src.decision.confidence import compute_confidence, level
from src.decision.exploration import assign_slots
from src.decision.repository import (
    DecisionRepository,
    QualitySnapshotRepository,
    get_decision_repository,
    get_quality_repository,
)
from src.decision.scoring import (
    build_quality_snapshot,
    confidence_adjusted_score,
    personal_match_score,
    raw_recommendation_score,
)
from src.reputation.snapshot_repository import (
    ReputationSnapshotRepository,
    get_reputation_repository,
)
from src.visual.repository import VisualAssessmentRepository, get_visual_repository


class RecommendationDecisionService:
    def __init__(
        self,
        *,
        reputation_repository: ReputationSnapshotRepository | None = None,
        visual_repository: VisualAssessmentRepository | None = None,
        decision_repository: DecisionRepository | None = None,
        quality_repository: QualitySnapshotRepository | None = None,
    ) -> None:
        self.reputation_repository = reputation_repository or get_reputation_repository()
        self.visual_repository = visual_repository or get_visual_repository()
        self.decision_repository = decision_repository or get_decision_repository()
        self.quality_repository = quality_repository or get_quality_repository()

    def decide(
        self,
        hotels: list[Hotel],
        intent: ParsedIntent,
        *,
        request_id: str | None = None,
        session_id: str | None = None,
        user_id: str | None = None,
        degradation_by_hotel: dict[str, list[str]] | None = None,
        eligibility_by_hotel: dict[str, EligibilityDecision] | None = None,
    ) -> list[RecommendationDecision]:
        degradation_by_hotel = degradation_by_hotel or {}
        eligibility_by_hotel = eligibility_by_hotel or {}
        decisions: list[RecommendationDecision] = []
        for hotel in hotels:
            eligibility = eligibility_by_hotel.get(hotel.id)
            if eligibility and eligibility.eligibility != "eligible":
                continue
            if hotel.identity_confidence < 0.6:
                continue
            reputation = self.reputation_repository.get_latest(hotel.id)
            visual = self.visual_repository.get_latest(hotel.id)
            quality = build_quality_snapshot(hotel.id, reputation, visual)
            self.quality_repository.save(quality)
            match_score, matched, unmatched = personal_match_score(
                hotel, intent, visual, reputation
            )
            degradations = list(degradation_by_hotel.get(hotel.id, []))
            if not reputation:
                degradations.append("reputation_snapshot_missing")
            if not visual:
                degradations.append("visual_assessment_missing")
            confidence, components = compute_confidence(
                intent,
                reputation,
                visual,
                degradation_reasons=degradations,
                hotel_identity_confidence=hotel.identity_confidence,
            )
            raw_score = raw_recommendation_score(quality.hotel_quality_score, match_score)
            adjusted = confidence_adjusted_score(raw_score, confidence)
            risks = list(reputation.active_risks) if reputation else []
            data_gaps = []
            if not reputation:
                data_gaps.append("缺少动态评价证据快照")
            if not visual:
                data_gaps.append("缺少多场景视觉评估")
            data_gaps.extend(item for item in unmatched if item.startswith(("待核实：", "缺少")))
            evidence_ids = []
            if reputation:
                evidence_ids = (
                    reputation.top_positive_evidence_ids + reputation.top_negative_evidence_ids
                )
            decisions.append(
                RecommendationDecision(
                    decision_id=str(uuid.uuid4()),
                    hotel_uid=hotel.id,
                    session_id=session_id,
                    request_id=request_id,
                    user_id_hash=(
                        hashlib.sha256(user_id.encode("utf-8")).hexdigest()[:16]
                        if user_id
                        else None
                    ),
                    hotel_quality_score=quality.hotel_quality_score,
                    quality_confidence=quality.quality_confidence,
                    personal_match_score=match_score,
                    raw_recommendation_score=raw_score,
                    confidence_adjusted_score=adjusted,
                    recommendation_confidence=confidence,
                    confidence_level=level(confidence),
                    confidence_components=components,
                    trend=reputation.trend if reputation else Trend.UNCERTAIN,
                    matched_factors=matched,
                    unmatched_factors=unmatched,
                    data_gaps=data_gaps,
                    risk_flags=risks,
                    degradation_reasons=list(dict.fromkeys(degradations)),
                    evidence_ids=list(dict.fromkeys(evidence_ids)),
                    quality_snapshot_id=quality.snapshot_id,
                    visual_assessment_id=visual.assessment_id if visual else None,
                    model_versions={"visual": visual.model_version if visual else "missing"},
                    prompt_versions={"visual": visual.prompt_version if visual else "missing"},
                    eligibility=eligibility.eligibility if eligibility else "eligible",
                    constraint_results=(
                        [item.model_dump(mode="json") for item in eligibility.results]
                        if eligibility
                        else []
                    ),
                    satisfied_constraints=(
                        eligibility.satisfied_constraints if eligibility else []
                    ),
                    unverified_constraints=(
                        eligibility.unverified_constraints if eligibility else []
                    ),
                    constraint_policy_version=(eligibility.policy_version if eligibility else None),
                )
            )

        ranked = assign_slots(decisions, top_k=get_settings().agents.top_k)
        self.decision_repository.save_many(ranked)
        return ranked
