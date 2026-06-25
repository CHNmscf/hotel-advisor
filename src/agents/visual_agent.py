"""Visual Agent — 房间图片获取与装修风格分析

职责：获取图片 → Vision LLM 分析 → 输出 visual_score
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from src.agents.state import AgentState
from src.core.observability import observed_span, record_event
from src.skills.analyze_room_style import AnalyzeRoomStyle
from src.skills.fetch_room_images import FetchRoomImages

logger = logging.getLogger(__name__)


async def visual_agent_node(state: AgentState) -> dict[str, Any]:
    """Visual Agent 节点：获取图片 → 风格分析 → visual_score"""
    candidates = state.get("candidates", [])
    if not candidates:
        logger.warning("Visual Agent: no candidates to score")
        return {"visual_scores": {}}

    intent = state.get("parsed_intent")
    style_pref = intent.style_preference if intent else ""

    logger.info("Visual Agent: scoring %d candidates", len(candidates))

    # 1. 补充图片
    fetch_skill = FetchRoomImages()
    with observed_span("agent", "visual_agent.fetch_images", summary="Fetch room images") as span:
        span["candidate_count"] = len(candidates)
        candidates = await fetch_skill.execute(hotels=candidates)

    # 2. 并发分析风格（Vision LLM 较重，限制并发数）
    analyze_skill = AnalyzeRoomStyle()
    semaphore = asyncio.Semaphore(3)

    async def _analyze_one(hotel):
        async with semaphore:
            try:
                result = await analyze_skill.execute(
                    hotel=hotel,
                    style_preference=style_pref,
                )
                return hotel.id, result["visual_score"]
            except Exception as e:
                logger.warning("Visual Agent failed for %s: %s", hotel.name, e)
                record_event(
                    component="agent",
                    operation="visual_agent.hotel_failed",
                    status="degraded",
                    summary="Visual score fell back for one hotel",
                    fallback_reason="vision_exception",
                    error_type=e.__class__.__name__,
                    error_message=str(e),
                )
                return hotel.id, 50.0

    results = await asyncio.gather(*[_analyze_one(h) for h in candidates])
    visual_scores: dict[str, float] = {r[0]: r[1] for r in results}

    logger.info("Visual Agent: completed, scored %d hotels", len(visual_scores))
    return {
        "candidates": candidates,  # 更新了 image_urls
        "visual_scores": visual_scores,
    }
