"""推荐置信度七因子计算。"""

from __future__ import annotations

from src.core.types import (
    ConfidenceLevel,
    HotelReputationSnapshot,
    ParsedIntent,
    VisualAssessment,
)


def level(value: float) -> ConfidenceLevel:
    if value >= 0.75:
        return ConfidenceLevel.HIGH
    if value >= 0.50:
        return ConfidenceLevel.MEDIUM
    return ConfidenceLevel.LOW


def compute_confidence(
    intent: ParsedIntent,
    reputation: HotelReputationSnapshot | None,
    visual: VisualAssessment | None,
    *,
    hotel_identity_confidence: float = 1.0,
    degradation_reasons: list[str] | None = None,
) -> tuple[float, dict[str, float]]:
    degradation_reasons = degradation_reasons or []
    review_coverage = reputation.reputation_confidence if reputation else 0.0
    if reputation and reputation.dimension_scores:
        recent_counts = [
            item.recent_evidence_count / max(1, item.effective_evidence_count)
            for item in reputation.dimension_scores.values()
            if item.effective_evidence_count > 0
        ]
        recency_coverage = sum(recent_counts) / len(recent_counts) if recent_counts else 0.0
        source_diversity = min(
            1.0,
            sum(item.source_count for item in reputation.dimension_scores.values())
            / max(1, 2 * len(reputation.dimension_scores)),
        )
    else:
        recency_coverage = 0.0
        source_diversity = 0.0
    visual_completeness = visual.visual_confidence if visual else 0.0

    intent_completeness = 0.6 if intent.location else 0.0
    if intent.scenario.value != "unknown":
        intent_completeness += 0.15
    if intent.extra_requirements:
        intent_completeness += 0.15
    if intent.style_preference:
        intent_completeness += 0.10
    intent_completeness = min(1.0, intent_completeness)

    execution = max(0.0, 1.0 - 0.25 * len(set(degradation_reasons)))
    components = {
        "review_evidence_coverage": round(review_coverage, 4),
        "recency_coverage": round(recency_coverage, 4),
        "cross_source_consistency": round(source_diversity, 4),
        "visual_completeness": round(visual_completeness, 4),
        "intent_completeness": round(intent_completeness, 4),
        "hotel_identity_confidence": round(max(0.0, min(1.0, hotel_identity_confidence)), 4),
        "agent_execution_completeness": round(execution, 4),
    }
    value = (
        0.25 * components["review_evidence_coverage"]
        + 0.20 * components["recency_coverage"]
        + 0.15 * components["cross_source_consistency"]
        + 0.15 * components["visual_completeness"]
        + 0.10 * components["intent_completeness"]
        + 0.10 * components["hotel_identity_confidence"]
        + 0.05 * components["agent_execution_completeness"]
    )
    return round(value, 4), components
