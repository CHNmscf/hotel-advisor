"""图片来源建模、感知簇去重和最低质量过滤。"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable

from src.visual.image_asset import HotelImageAsset

VALID_SCENES = {"room", "bathroom", "public_area", "exterior", "restaurant", "facility", "unknown"}


def asset_from_url(
    *,
    hotel_uid: str,
    image_url: str,
    source_platform: str,
    source_url: str,
    scene_type: str = "unknown",
    identity_confidence: float = 1.0,
) -> HotelImageAsset:
    digest = hashlib.sha256(image_url.strip().encode("utf-8")).hexdigest()
    return HotelImageAsset(
        hotel_uid=hotel_uid,
        source_platform=source_platform,
        source_url=source_url,
        image_url=image_url,
        content_hash=digest,
        perceptual_hash=digest[:16],
        scene_type=scene_type if scene_type in VALID_SCENES else "unknown",
        identity_confidence=identity_confidence,
    )


def deduplicate_assets(assets: Iterable[HotelImageAsset]) -> list[HotelImageAsset]:
    """按内容哈希/感知哈希去重，并过滤明显不可用或可能串店的图片。"""

    seen: set[str] = set()
    result: list[HotelImageAsset] = []
    for asset in assets:
        if not asset.image_url or asset.identity_confidence < 0.6:
            continue
        if asset.watermark_ratio > 0.6 or asset.people_ratio > 0.7:
            continue
        key = asset.perceptual_hash or asset.content_hash
        if key in seen:
            continue
        seen.add(key)
        result.append(asset)
    return result
