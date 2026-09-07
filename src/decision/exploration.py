"""Top K 主推荐与新酒店/改善酒店探索位。"""

from __future__ import annotations

from src.core.settings import DecisionConfig, get_settings
from src.core.types import RecommendationDecision, RecommendationSlot, Trend


def assign_slots(
    decisions: list[RecommendationDecision],
    *,
    top_k: int,
    config: DecisionConfig | None = None,
) -> list[RecommendationDecision]:
    cfg = config or get_settings().decision
    safe = [d for d in decisions if "critical_recent_issue" not in d.risk_flags]
    critical = [d for d in decisions if "critical_recent_issue" in d.risk_flags]
    improving = [
        d for d in safe if d.trend is Trend.IMPROVING and d.recommendation_confidence >= 0.5
    ]
    new_hotels = [
        d
        for d in safe
        if d.quality_confidence < 0.5
        and d.hotel_quality_score is not None
        and d.hotel_quality_score >= 60
    ]
    reserved_ids: set[str] = set()
    selected: list[RecommendationDecision] = []

    for item in sorted(improving, key=lambda d: d.confidence_adjusted_score, reverse=True)[
        : cfg.exploration_slots.improving_hotel
    ]:
        selected.append(
            item.model_copy(update={"slot_type": RecommendationSlot.IMPROVING_EXPLORATION})
        )
        reserved_ids.add(item.decision_id)
    for item in sorted(new_hotels, key=lambda d: d.confidence_adjusted_score, reverse=True):
        if (
            len([d for d in selected if d.slot_type is RecommendationSlot.NEW_EXPLORATION])
            >= cfg.exploration_slots.new_hotel
        ):
            break
        if item.decision_id not in reserved_ids:
            selected.append(
                item.model_copy(update={"slot_type": RecommendationSlot.NEW_EXPLORATION})
            )
            reserved_ids.add(item.decision_id)

    main_count = max(0, min(cfg.exploration_slots.main, top_k - len(selected)))
    main = [
        d for d in safe if d.decision_id not in reserved_ids and d.recommendation_confidence >= 0.5
    ]
    main.sort(key=lambda d: d.confidence_adjusted_score, reverse=True)
    output = [
        d.model_copy(update={"slot_type": RecommendationSlot.MAIN}) for d in main[:main_count]
    ]
    output.extend(selected)

    remaining_pool = safe + (critical if len(output) >= 3 else [])
    remaining = [
        d
        for d in remaining_pool
        if d.decision_id not in {item.decision_id for item in output}
        and d.recommendation_confidence >= 0.5
    ]
    remaining.sort(key=lambda d: d.confidence_adjusted_score, reverse=True)
    output.extend(remaining[: max(0, top_k - len(output))])

    # 主推荐先展示；探索位仍保留明确 slot_type。严重风险不能进入前三。
    output.sort(
        key=lambda d: (
            "critical_recent_issue" in d.risk_flags,
            -d.confidence_adjusted_score,
        )
    )
    return [item.model_copy(update={"rank": index}) for index, item in enumerate(output[:top_k], 1)]
