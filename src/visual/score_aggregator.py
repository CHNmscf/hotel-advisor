"""多图、多场景视觉 V2 稳健聚合。"""

from __future__ import annotations

import statistics
from collections import defaultdict

from src.core.settings import VisualV2Config, get_settings
from src.visual.image_asset import HotelImageAsset, ImageAssessment

DIMENSION_WEIGHTS = {
    "visible_cleanliness": 0.22,
    "maintenance_newness": 0.18,
    "lighting_space": 0.15,
    "design_coherence": 0.15,
    "authenticity": 0.10,
    "cross_image_consistency": 0.10,
    "scene_uniqueness": 0.10,
}

SCENE_WEIGHTS = {
    "room": 0.35,
    "bathroom": 0.25,
    "public_area": 0.15,
    "exterior": 0.10,
    "restaurant": 0.075,
    "facility": 0.075,
    "unknown": 0.05,
}


def _scene_dimension_medians(
    assessments: list[ImageAssessment],
) -> dict[str, dict[str, float]]:
    by_scene: dict[str, list[ImageAssessment]] = defaultdict(list)
    for item in assessments:
        if item.visible:
            by_scene[item.scene_type].append(item)

    result: dict[str, dict[str, float]] = {}
    base_dimensions = [key for key in DIMENSION_WEIGHTS if key != "cross_image_consistency"]
    for scene, items in by_scene.items():
        scores: dict[str, float] = {}
        for dimension in base_dimensions:
            values = [
                getattr(item, dimension) for item in items if getattr(item, dimension) is not None
            ]
            if values:
                scores[dimension] = statistics.median(values)
        result[scene] = scores
    return result


def aggregate_dimension_scores(assessments: list[ImageAssessment]) -> dict[str, float]:
    scenes = _scene_dimension_medians(assessments)
    output: dict[str, float] = {}
    base_dimensions = [key for key in DIMENSION_WEIGHTS if key != "cross_image_consistency"]
    for dimension in base_dimensions:
        available = [
            (scene, values[dimension]) for scene, values in scenes.items() if dimension in values
        ]
        if not available:
            continue
        total = sum(SCENE_WEIGHTS.get(scene, 0.05) for scene, _ in available)
        output[dimension] = round(
            sum(SCENE_WEIGHTS.get(scene, 0.05) * value for scene, value in available) / total,
            2,
        )

    all_quality_values = [
        item.visible_cleanliness
        for item in assessments
        if item.visible and item.visible_cleanliness is not None
    ]
    if len(all_quality_values) >= 2:
        output["cross_image_consistency"] = round(
            max(0.0, 100.0 - 2 * statistics.pstdev(all_quality_values)), 2
        )
    elif all_quality_values:
        output["cross_image_consistency"] = 50.0
    return output


def visual_confidence(
    assets: list[HotelImageAsset],
    assessments: list[ImageAssessment],
    *,
    config: VisualV2Config | None = None,
) -> float:
    cfg = config or get_settings().visual_v2
    valid_ids = {item.image_id for item in assessments if item.visible}
    valid_assets = [asset for asset in assets if asset.image_id in valid_ids]
    count_score = min(1.0, len(valid_assets) / cfg.min_images_high_confidence)
    scenes = {asset.scene_type for asset in valid_assets if asset.scene_type != "unknown"}
    coverage_score = min(1.0, len(scenes) / cfg.min_scenes_high_confidence)
    source_score = min(1.0, len({asset.source_platform for asset in valid_assets}) / 2)
    recency_known = sum(asset.published_at is not None for asset in valid_assets)
    recency_score = recency_known / len(valid_assets) if valid_assets else 0.0
    identity_score = (
        sum(asset.identity_confidence for asset in valid_assets) / len(valid_assets)
        if valid_assets
        else 0.0
    )
    consistency_values = [
        item.visible_cleanliness for item in assessments if item.visible_cleanliness is not None
    ]
    consistency_confidence = min(1.0, len(consistency_values) / 4)
    confidence = (
        0.25 * count_score
        + 0.25 * coverage_score
        + 0.15 * source_score
        + 0.15 * recency_score
        + 0.10 * identity_score
        + 0.10 * consistency_confidence
    )
    if len(valid_assets) < cfg.min_images_medium_confidence or len(scenes) < 2:
        confidence = min(confidence, 0.49)
    elif (
        len(valid_assets) < cfg.min_images_high_confidence
        or len(scenes) < cfg.min_scenes_high_confidence
        or not {"room", "bathroom"}.issubset(scenes)
    ):
        confidence = min(confidence, 0.74)
    return round(confidence, 4)


def objective_visual_score(dimension_scores: dict[str, float]) -> float | None:
    available = [
        (key, value) for key, value in dimension_scores.items() if key in DIMENSION_WEIGHTS
    ]
    if not available:
        return None
    total = sum(DIMENSION_WEIGHTS[key] for key, _ in available)
    score = sum(DIMENSION_WEIGHTS[key] * value for key, value in available) / total
    if dimension_scores.get("visible_cleanliness", 100) < 50:
        score = min(score, 55)
    if dimension_scores.get("maintenance_newness", 100) < 45:
        score = min(score, 60)
    return round(score, 2)
