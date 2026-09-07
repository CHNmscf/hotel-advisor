"""酒店图片场景分类的确定性兜底规则。"""

from __future__ import annotations

from src.visual.image_governance import VALID_SCENES

SCENE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "bathroom": ("bathroom", "bath", "toilet", "washroom", "卫浴", "卫生间", "浴室"),
    "public_area": ("lobby", "hall", "public", "大堂", "前台", "公共区"),
    "exterior": ("exterior", "facade", "building", "外观", "建筑", "门头"),
    "restaurant": ("restaurant", "breakfast", "dining", "餐厅", "早餐"),
    "facility": ("gym", "pool", "laundry", "facility", "健身", "泳池", "洗衣"),
    "room": ("room", "bed", "suite", "guestroom", "客房", "卧室", "套房", "大床", "双床"),
}


def normalize_scene(value: str | None, *, fallback_text: str = "") -> str:
    """规范模型场景标签；无法确认时只基于非敏感文本线索兜底。"""

    normalized = (value or "").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "lobby": "public_area",
        "public": "public_area",
        "guest_room": "room",
        "guestroom": "room",
        "bath": "bathroom",
        "dining": "restaurant",
    }
    normalized = aliases.get(normalized, normalized)
    if normalized in VALID_SCENES:
        return normalized

    haystack = fallback_text.lower()
    for scene, keywords in SCENE_KEYWORDS.items():
        if any(keyword.lower() in haystack for keyword in keywords):
            return scene
    return "unknown"
