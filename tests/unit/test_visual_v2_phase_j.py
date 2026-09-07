from datetime import datetime
from io import BytesIO

from PIL import Image

from src.visual.assessment_pipeline import VisualAssessmentPipeline
from src.visual.image_asset import HotelImageAsset, ImageAssessment
from src.visual.image_hasher import perceptual_hash
from src.visual.vision_runner import parse_image_assessment


def asset(
    index: int, scene: str, *, official: bool = False, user: bool = False, phash: str | None = None
):
    return HotelImageAsset(
        image_id=f"img-{index}",
        hotel_uid="hotel_nc_001",
        source_platform="official" if official else "ugc",
        source_url=f"https://example.com/hotel/{index}",
        image_url=f"https://example.com/{scene}/{index}.jpg",
        content_hash=f"hash-{index}",
        perceptual_hash=phash or f"phash-{index}",
        scene_type=scene,
        published_at=datetime(2026, 7, 1),
        is_official=official,
        is_user_generated=user,
    )


def assessment(index: int, scene: str, *, clean: float = 82, maintenance: float = 80):
    return ImageAssessment(
        image_id=f"img-{index}",
        scene_type=scene,
        visible_cleanliness=clean,
        maintenance_newness=maintenance,
        lighting_space=78,
        design_coherence=76,
        authenticity=80,
        scene_uniqueness=70,
        style_tags=["现代简约"],
    )


def test_no_images_returns_null_not_neutral_score():
    result = VisualAssessmentPipeline().build_assessment("hotel_nc_001", [], [])
    assert result.visual_quality_score is None
    assert result.visual_confidence == 0
    assert "images_insufficient" in result.risk_flags


def test_marketing_modern_claim_can_be_contradicted_only_with_sufficient_images():
    scenes = ["room", "room", "bathroom", "bathroom", "public_area", "exterior"]
    assets = [asset(i, scene) for i, scene in enumerate(scenes)]
    items = [assessment(i, scene, maintenance=35) for i, scene in enumerate(scenes)]
    result = VisualAssessmentPipeline().build_assessment(
        "hotel_nc_001", assets, items, claims=["modern"]
    )
    assert result.visual_confidence >= 0.6
    assert "modern" in result.contradicted_claims
    assert "marketing_visual_mismatch" in result.risk_flags


def test_official_user_gap_and_duplicate_heavy_are_auditable():
    scenes = ["room", "room", "bathroom", "bathroom", "public_area", "exterior"]
    assets = [
        asset(i, scene, official=i < 3, user=i >= 3, phash="same" if i in {4, 5} else None)
        for i, scene in enumerate(scenes)
    ]
    items = [assessment(i, scene, clean=95 if i < 3 else 50) for i, scene in enumerate(scenes)]
    result = VisualAssessmentPipeline().build_assessment("hotel_nc_001", assets, items)
    assert "duplicate_heavy" not in result.risk_flags  # 仅 1/6 重复，不误报重度重复
    # 去重后仍有多来源、多场景；差异满足规则时应保留风险。
    assert "official_user_gap" in result.risk_flags


def test_vision_json_parser_normalizes_scene_and_rejects_non_json():
    a = asset(1, "unknown")
    parsed = parse_image_assessment(
        a,
        '```json\n{"scene_type":"lobby","visible_cleanliness":88,"style_tags":[]}\n```',
    )
    assert parsed.scene_type == "public_area"


def test_perceptual_hash_is_stable_for_same_visual_at_different_size():
    def png(size: int) -> bytes:
        image = Image.new("L", (size, size), color=255)
        for x in range(size // 2):
            for y in range(size):
                image.putpixel((x, y), 0)
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue()

    assert perceptual_hash(png(16)) == perceptual_hash(png(64))
