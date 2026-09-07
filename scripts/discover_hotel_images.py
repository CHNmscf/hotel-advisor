"""从发布酒店目录发现公开图片，并输出可追溯 HotelImageAsset JSONL。"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.core.hotel_catalog import launch_catalog, normalize_hotel_name
from src.libs.search import get_search
from src.pipeline.evidence_card import EvidenceCard
from src.visual.image_governance import asset_from_url, deduplicate_assets
from src.visual.image_hasher import enrich_asset_hashes


async def main(args: argparse.Namespace) -> None:
    search = get_search()
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    assets_written = 0
    async with (
        httpx.AsyncClient(timeout=20) as client,
        output.open("w", encoding="utf-8") as handle,
    ):
        for hotel in launch_catalog():
            hotel_uid = EvidenceCard.generate_hotel_uid(hotel["name"], hotel["city"])
            results = await search.search_images(
                f"{hotel['name']} {hotel['city']} 客房 卫生间 大堂 实拍",
                num_results=args.max_images,
            )
            assets = []
            canonical = normalize_hotel_name(hotel["name"])
            for result in results:
                title = normalize_hotel_name(result.title)
                identity = 0.9 if canonical and canonical in title else 0.55
                if not result.image_url or not result.source_url:
                    continue
                asset = asset_from_url(
                    hotel_uid=hotel_uid,
                    image_url=result.image_url,
                    source_platform="image_search",
                    source_url=result.source_url,
                    identity_confidence=identity,
                )
                try:
                    assets.append(await enrich_asset_hashes(asset, client=client))
                except (httpx.HTTPError, OSError, ValueError):
                    continue
            for asset in deduplicate_assets(assets):
                handle.write(asset.model_dump_json() + "\n")
                assets_written += 1
    print(json.dumps({"hotels": len(launch_catalog()), "assets": assets_written}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="发现酒店公开图片资产")
    parser.add_argument("--output", default="data/visual/discovered_assets.jsonl")
    parser.add_argument("--max-images", type=int, default=20)
    asyncio.run(main(parser.parse_args()))
