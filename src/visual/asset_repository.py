"""图片资产和逐图 Vision 结果的审计存储。"""

from __future__ import annotations

import json
from pathlib import Path

from src.visual.image_asset import HotelImageAsset, ImageAssessment


class ImageAuditRepository:
    def __init__(self, assets_path: str | Path, assessments_path: str | Path) -> None:
        self.assets_path = Path(assets_path)
        self.assessments_path = Path(assessments_path)

    def save_batch(
        self,
        assets: list[HotelImageAsset],
        assessments: list[ImageAssessment],
        *,
        model_version: str,
        prompt_version: str,
    ) -> None:
        if assets:
            self.assets_path.parent.mkdir(parents=True, exist_ok=True)
            with self.assets_path.open("a", encoding="utf-8") as handle:
                for asset in assets:
                    handle.write(asset.model_dump_json() + "\n")
        if assessments:
            self.assessments_path.parent.mkdir(parents=True, exist_ok=True)
            with self.assessments_path.open("a", encoding="utf-8") as handle:
                for assessment in assessments:
                    payload = assessment.model_dump()
                    payload["model_version"] = model_version
                    payload["prompt_version"] = prompt_version
                    handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
