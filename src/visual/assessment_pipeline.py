"""离线视觉 V2 评估编排。"""

from __future__ import annotations

import uuid
from collections import Counter
from statistics import mean

from src.core.settings import VisualV2Config, get_settings
from src.core.types import VisualAssessment
from src.visual.claim_consistency import evaluate_claims
from src.visual.image_asset import HotelImageAsset, ImageAssessment
from src.visual.image_governance import deduplicate_assets
from src.visual.score_aggregator import (
    aggregate_dimension_scores,
    objective_visual_score,
    visual_confidence,
)
from src.visual.style_classifier import classify_visual_style


class VisualAssessmentPipeline:
    def __init__(self, config: VisualV2Config | None = None) -> None:
        self.config = config or get_settings().visual_v2

    def build_assessment(
        self,
        hotel_uid: str,
        assets: list[HotelImageAsset],
        image_assessments: list[ImageAssessment],
        *,
        claims: list[str] | None = None,
        style_preference: str | None = None,
        model_version: str = "unknown",
        prompt_version: str = "visual_v2.0",
    ) -> VisualAssessment:
        original_count = len(assets)
        identity_uncertain = any(asset.identity_confidence < 0.6 for asset in assets)
        assets = deduplicate_assets(assets)
        valid_ids = {asset.image_id for asset in assets}
        image_assessments = [item for item in image_assessments if item.image_id in valid_ids]
        if not assets or not image_assessments:
            return VisualAssessment(
                assessment_id=str(uuid.uuid4()),
                hotel_uid=hotel_uid,
                visual_quality_score=None,
                visual_confidence=0.0,
                risk_flags=["images_insufficient"],
                model_version=model_version,
                prompt_version=prompt_version,
                summary="暂无足够的可验证酒店图片",
            )

        dimensions = aggregate_dimension_scores(image_assessments)
        confidence = visual_confidence(assets, image_assessments, config=self.config)
        claim_result = evaluate_claims(
            claims or [],
            dimensions,
            visual_confidence=confidence,
            max_penalty=self.config.max_claim_mismatch_penalty,
        )
        raw_score = objective_visual_score(dimensions)
        official_ids = {asset.image_id for asset in assets if asset.is_official}
        user_ids = {asset.image_id for asset in assets if asset.is_user_generated}
        official_clean = [
            item.visible_cleanliness
            for item in image_assessments
            if item.image_id in official_ids and item.visible_cleanliness is not None
        ]
        user_clean = [
            item.visible_cleanliness
            for item in image_assessments
            if item.image_id in user_ids and item.visible_cleanliness is not None
        ]
        official_user_gap = (
            bool(official_clean and user_clean)
            and abs(mean(official_clean) - mean(user_clean)) >= 20
            and confidence >= 0.6
        )
        official_user_gap_penalty = 8.0 if official_user_gap else 0.0
        quality_score = (
            max(
                0.0,
                round(raw_score - claim_result.penalty - official_user_gap_penalty, 2),
            )
            if raw_score is not None
            else None
        )

        tags = [tag for item in image_assessments for tag in item.style_tags]
        preference_match = None
        if style_preference:
            matched = sum(
                1
                for tag in tags
                if style_preference.lower() in tag.lower()
                or tag.lower() in style_preference.lower()
            )
            preference_match = round(40 + 60 * min(1.0, matched / max(1, len(tags))), 2)

        scenes = sorted({asset.scene_type for asset in assets if asset.scene_type != "unknown"})
        risks: list[str] = []
        if len(assets) < self.config.min_images_medium_confidence:
            risks.append("images_insufficient")
        if original_count and len(assets) / original_count < 0.7:
            risks.append("duplicate_heavy")
        if len(scenes) < 2:
            risks.append("single_scene_only")
        if any(asset.published_at is None for asset in assets):
            risks.append("image_date_unknown")
        if claim_result.contradicted:
            risks.append("marketing_visual_mismatch")
        if identity_uncertain:
            risks.append("identity_uncertain")
        if official_user_gap:
            risks.append("official_user_gap")
        if any(
            (item.authenticity is not None and item.authenticity < 45) for item in image_assessments
        ):
            risks.append("render_or_heavy_edit_suspected")
        if len({asset.source_platform for asset in assets}) == 1:
            risks.append("single_image_source")

        common_tags = [tag for tag, _ in Counter(tags).most_common(3)]
        summary = "、".join(common_tags) if common_tags else "已完成多图客观视觉分析"
        return VisualAssessment(
            assessment_id=str(uuid.uuid4()),
            hotel_uid=hotel_uid,
            visual_quality_score=quality_score,
            visual_preference_match=preference_match,
            visual_confidence=confidence,
            claim_consistency=claim_result.score,
            dimension_scores=dimensions,
            scene_coverage=scenes,
            supported_claims=claim_result.supported,
            contradicted_claims=claim_result.contradicted,
            risk_flags=risks,
            image_ids=[asset.image_id for asset in assets],
            summary=summary,
            style_classification=classify_visual_style(dimensions, tags),
            model_version=model_version,
            prompt_version=prompt_version,
        )

    async def analyze_assets(
        self,
        hotel_uid: str,
        assets: list[HotelImageAsset],
        vision_llm: object,
        *,
        claims: list[str] | None = None,
        style_preference: str | None = None,
        model_version: str | None = None,
    ) -> tuple[VisualAssessment, list[HotelImageAsset], list[ImageAssessment]]:
        """完整离线链路：图片治理、单图分析、稳健聚合和快照生成。"""

        from src.visual.vision_runner import OfflineVisionRunner

        governed = deduplicate_assets(assets)
        runner = OfflineVisionRunner(vision_llm)
        normalized_assets, image_assessments = await runner.analyze(governed)
        normalized_by_id = {asset.image_id: asset for asset in normalized_assets}
        build_assets = [normalized_by_id.get(asset.image_id, asset) for asset in assets]
        assessment = self.build_assessment(
            hotel_uid,
            build_assets,
            image_assessments,
            claims=claims,
            style_preference=style_preference,
            model_version=model_version or get_settings().llm.vision_model,
        )
        return assessment, normalized_assets, image_assessments
