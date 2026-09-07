"""酒店客观质量、个人匹配与推荐稳健分。"""

from __future__ import annotations

import uuid
from datetime import datetime

from src.core.settings import DecisionConfig, get_settings
from src.core.types import (
    Hotel,
    HotelQualitySnapshot,
    HotelReputationSnapshot,
    ParsedIntent,
    VisualAssessment,
)


def build_quality_snapshot(
    hotel_uid: str,
    reputation: HotelReputationSnapshot | None,
    visual: VisualAssessment | None,
    *,
    config: DecisionConfig | None = None,
) -> HotelQualitySnapshot:
    cfg = config or get_settings().decision
    values: list[tuple[float, float]] = []
    if reputation and reputation.dynamic_reputation_score is not None:
        values.append(
            (
                cfg.quality_weights.dynamic_reputation,
                reputation.dynamic_reputation_score,
            )
        )
    if visual and visual.visual_quality_score is not None:
        values.append((cfg.quality_weights.visual_quality, visual.visual_quality_score))

    if values:
        total_weight = sum(weight for weight, _ in values)
        quality_score = sum(weight * value for weight, value in values) / total_weight
    else:
        quality_score = None

    quality_confidence = cfg.quality_weights.dynamic_reputation * (
        reputation.reputation_confidence if reputation else 0.0
    ) + cfg.quality_weights.visual_quality * (visual.visual_confidence if visual else 0.0)
    return HotelQualitySnapshot(
        snapshot_id=str(uuid.uuid4()),
        hotel_uid=hotel_uid,
        hotel_quality_score=round(quality_score, 2) if quality_score is not None else None,
        quality_confidence=round(quality_confidence, 4),
        reputation_snapshot_id=reputation.snapshot_id if reputation else None,
        visual_assessment_id=visual.assessment_id if visual else None,
        snapshot_at=datetime.now(),
    )


def personal_match_score(
    hotel: Hotel,
    intent: ParsedIntent,
    visual: VisualAssessment | None,
    reputation: HotelReputationSnapshot | None = None,
) -> tuple[float, list[str], list[str]]:
    factors: list[tuple[float, float, str]] = []
    matched: list[str] = []
    unmatched: list[str] = []

    requested_location = (intent.location or "").lower()
    location_text = f"{hotel.city}{hotel.address}{hotel.name}".lower()
    if requested_location and requested_location in location_text:
        location_match = 100.0
    elif hotel.city and hotel.city.lower() in requested_location:
        location_match = 65.0
    else:
        location_match = 20.0
    factors.append((0.30, location_match, "地点"))
    if location_match >= 80:
        matched.append("地点/区域")
    else:
        unmatched.append("地点/区域距离待核实")

    if intent.scenario.value != "unknown":
        scenario_tokens = {
            "business": ["商务", "办公", "发票", "地铁"],
            "family": ["亲子", "家庭", "儿童", "安全"],
            "couple": ["情侣", "浪漫", "景观", "江景"],
            "budget": ["经济", "性价比", "便宜"],
            "leisure": ["度假", "休闲", "景观", "设计"],
        }[intent.scenario.value]
        tag_text = " ".join(hotel.tags)
        if any(token in tag_text for token in scenario_tokens):
            factors.append((0.25, 90.0, "出行场景"))
            matched.append("出行场景")
        else:
            scenario_dimensions = {
                "business": ["service", "traffic", "noise"],
                "family": ["hygiene", "facility"],
                "couple": ["noise", "location"],
                "budget": ["value", "hygiene"],
                "leisure": ["location", "service", "facility"],
            }[intent.scenario.value]
            values = _reputation_values(reputation, scenario_dimensions)
            if values:
                score = sum(values) / len(values)
                factors.append((0.25, score, "出行场景"))
                (matched if score >= 70 else unmatched).append("出行场景")
            else:
                unmatched.append("待核实：出行场景")

    if intent.extra_requirements:
        requirement_scores: list[float] = []
        for requirement in intent.extra_requirements:
            if any(requirement in tag or tag in requirement for tag in hotel.tags):
                requirement_scores.append(100.0)
                matched.append(requirement)
                continue
            dimension = _requirement_dimension(requirement)
            values = _reputation_values(reputation, [dimension] if dimension else [])
            if values:
                score = values[0]
                requirement_scores.append(score)
                (matched if score >= 70 else unmatched).append(requirement)
            else:
                unmatched.append(f"待核实：{requirement}")
        if requirement_scores:
            factors.append((0.25, sum(requirement_scores) / len(requirement_scores), "显式要求"))

    if intent.style_preference:
        if visual and visual.visual_preference_match is not None:
            score = visual.visual_preference_match
            factors.append((0.20, score, "视觉偏好"))
            (matched if score >= 70 else unmatched).append(f"风格：{intent.style_preference}")
        else:
            unmatched.append(f"缺少风格证据：{intent.style_preference}")

    total_weight = sum(weight for weight, _, _ in factors)
    score = sum(weight * value for weight, value, _ in factors) / total_weight
    return round(score, 2), list(dict.fromkeys(matched)), list(dict.fromkeys(unmatched))


def _reputation_values(
    reputation: HotelReputationSnapshot | None,
    dimensions: list[str],
) -> list[float]:
    if not reputation:
        return []
    return [
        snapshot.score
        for dimension in dimensions
        if (snapshot := reputation.dimension_scores.get(dimension)) is not None
        and snapshot.score is not None
    ]


def _requirement_dimension(requirement: str) -> str | None:
    mappings = {
        "noise": ("安静", "隔音", "噪音"),
        "hygiene": ("卫生", "干净", "整洁"),
        "service": ("服务", "前台"),
        "breakfast": ("早餐", "含早"),
        "traffic": ("交通", "地铁", "车站"),
        "facility": ("设施", "健身", "泳池", "停车", "洗衣"),
        "value": ("性价比", "实惠"),
    }
    return next(
        (
            dimension
            for dimension, keywords in mappings.items()
            if any(keyword in requirement for keyword in keywords)
        ),
        None,
    )


def raw_recommendation_score(
    quality_score: float | None,
    match_score: float | None,
    *,
    config: DecisionConfig | None = None,
) -> float | None:
    cfg = config or get_settings().decision
    values: list[tuple[float, float]] = []
    if quality_score is not None:
        values.append((cfg.recommendation_weights.hotel_quality, quality_score))
    if match_score is not None:
        values.append((cfg.recommendation_weights.personal_match, match_score))
    if not values:
        return None
    total = sum(weight for weight, _ in values)
    return round(sum(weight * score for weight, score in values) / total, 2)


def confidence_adjusted_score(
    raw_score: float | None,
    confidence: float,
    *,
    config: DecisionConfig | None = None,
) -> float:
    cfg = config or get_settings().decision
    center = cfg.confidence_shrink_center
    if raw_score is None:
        return center
    return round(center + confidence * (raw_score - center), 2)
