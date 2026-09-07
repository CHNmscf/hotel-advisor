"""离线调用 Vision LLM 并严格解析单图结构化结果。"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

from src.core.settings import PROJECT_ROOT, get_settings
from src.visual.image_asset import HotelImageAsset, ImageAssessment
from src.visual.scene_classifier import normalize_scene


def _json_object(raw: str) -> dict[str, Any]:
    text = raw.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("Vision LLM 未返回 JSON 对象")
        value = json.loads(text[start : end + 1])
    if not isinstance(value, dict):
        raise ValueError("Vision LLM 输出必须是 JSON 对象")
    return value


def parse_image_assessment(asset: HotelImageAsset, raw: str) -> ImageAssessment:
    payload = _json_object(raw)
    payload["image_id"] = asset.image_id
    payload["scene_type"] = normalize_scene(
        payload.get("scene_type"),
        fallback_text=f"{asset.image_url} {asset.room_type_hint or ''}",
    )
    allowed = set(ImageAssessment.model_fields)
    return ImageAssessment.model_validate(
        {key: value for key, value in payload.items() if key in allowed}
    )


class OfflineVisionRunner:
    def __init__(
        self,
        vision_llm: Any,
        *,
        prompt_path: str | Path = "config/prompts/visual_analysis_v2.txt",
        concurrency: int = 3,
    ) -> None:
        self.vision_llm = vision_llm
        path = Path(prompt_path)
        self.prompt_path = path if path.is_absolute() else PROJECT_ROOT / path
        self.prompt = self.prompt_path.read_text(encoding="utf-8")
        self.concurrency = max(1, concurrency)

    async def analyze(
        self, assets: list[HotelImageAsset]
    ) -> tuple[list[HotelImageAsset], list[ImageAssessment]]:
        """逐图分析；单张失败不会污染其它图片或伪造中性分。"""

        semaphore = asyncio.Semaphore(self.concurrency)

        async def one(asset: HotelImageAsset) -> tuple[HotelImageAsset, ImageAssessment] | None:
            async with semaphore:
                try:
                    raw = await self.vision_llm.analyze_image(
                        asset.image_url,
                        self.prompt,
                        model=get_settings().llm.vision_model,
                    )
                    assessment = parse_image_assessment(asset, raw)
                    normalized_asset = asset.model_copy(
                        update={"scene_type": assessment.scene_type}
                    )
                    return normalized_asset, assessment
                except Exception:
                    return None

        results = await asyncio.gather(*(one(asset) for asset in assets))
        successful = [item for item in results if item is not None]
        return [item[0] for item in successful], [item[1] for item in successful]
