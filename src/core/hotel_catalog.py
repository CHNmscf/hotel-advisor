"""Phase J 发布酒店目录与候选实体对齐。"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from src.core.settings import PROJECT_ROOT, get_settings


def normalize_hotel_name(value: str) -> str:
    text = re.sub(r"[\s·•（）()\-_]", "", value).lower()
    return text.replace("酒店酒店", "酒店")


@lru_cache(maxsize=1)
def launch_catalog() -> list[dict[str, str]]:
    path = Path(get_settings().evidence_pipeline.seed_hotels_path)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    items: list[dict[str, str]] = []
    for file in path.glob("*.json") if path.exists() else []:
        payload = json.loads(file.read_text(encoding="utf-8"))
        for item in payload if isinstance(payload, list) else []:
            if item.get("city") == get_settings().release_scope.launch_city:
                items.append(item)
    return items


def resolve_launch_hotel(name: str, city: str = "") -> dict[str, str] | None:
    candidate = normalize_hotel_name(name)
    if city and get_settings().release_scope.launch_city not in city:
        return None
    for item in launch_catalog():
        canonical = normalize_hotel_name(item["name"])
        if candidate == canonical or (
            min(len(candidate), len(canonical)) >= 8
            and (candidate in canonical or canonical in candidate)
        ):
            return item
    return None
