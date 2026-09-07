"""从合规图片资产 JSONL 离线重建 VisualAssessment 快照。

输入每行是 HotelImageAsset JSON；可选 claims_by_hotel JSON 为
{"hotel_uid": ["modern", "newly_renovated"]}。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import defaultdict
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.core.settings import get_settings
from src.libs.llm.qwen_llm import QwenVisionLLM
from src.visual.assessment_pipeline import VisualAssessmentPipeline
from src.visual.asset_repository import ImageAuditRepository
from src.visual.image_asset import HotelImageAsset
from src.visual.repository import get_visual_repository


def load_assets(path: Path) -> dict[str, list[HotelImageAsset]]:
    grouped: dict[str, list[HotelImageAsset]] = defaultdict(list)
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            asset = HotelImageAsset.model_validate_json(line)
            grouped[asset.hotel_uid].append(asset)
    return grouped


async def main(args: argparse.Namespace) -> None:
    cfg = get_settings()
    assets_by_hotel = load_assets(Path(args.input))
    claims = json.loads(Path(args.claims).read_text(encoding="utf-8")) if args.claims else {}
    audit = ImageAuditRepository(
        PROJECT_ROOT / cfg.visual_v2.assets_path,
        PROJECT_ROOT / cfg.visual_v2.image_assessments_path,
    )
    snapshots = get_visual_repository()
    pipeline = VisualAssessmentPipeline()
    llm = QwenVisionLLM()
    completed = 0
    for hotel_uid, assets in assets_by_hotel.items():
        assessment, normalized, per_image = await pipeline.analyze_assets(
            hotel_uid,
            assets,
            llm,
            claims=claims.get(hotel_uid, []),
            model_version=cfg.llm.vision_model,
        )
        audit.save_batch(
            normalized,
            per_image,
            model_version=cfg.llm.vision_model,
            prompt_version=assessment.prompt_version,
        )
        snapshots.save(assessment)
        completed += 1
    print(
        json.dumps({"hotels": completed, "input_assets": sum(map(len, assets_by_hotel.values()))})
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="离线重建酒店视觉 V2 快照")
    parser.add_argument("--input", required=True, help="HotelImageAsset JSONL")
    parser.add_argument("--claims", help="酒店宣传 claim JSON")
    return parser.parse_args()


if __name__ == "__main__":
    asyncio.run(main(parse_args()))
