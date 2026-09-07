"""把维护状态与风格标签拆开，输出可评测的视觉类别。"""

from __future__ import annotations


def classify_visual_style(
    dimension_scores: dict[str, float],
    style_tags: list[str],
) -> str:
    maintenance = dimension_scores.get("maintenance_newness")
    design = dimension_scores.get("design_coherence")
    tags = " ".join(style_tags).lower()
    if maintenance is not None and maintenance < 50:
        return "aging"
    traditional = any(token in tags for token in ("传统", "复古", "新中式", "古典"))
    modern = any(token in tags for token in ("现代", "modern", "简约", "当代"))
    if traditional and maintenance is not None and maintenance >= 65:
        return "well_maintained_traditional"
    if (
        modern
        and maintenance is not None
        and design is not None
        and maintenance >= 70
        and design >= 65
    ):
        return "modern"
    return "uncertain"
