"""Price Agent — 跨平台比价与性价比评分

职责：为候选酒店补充多平台价格 → 计算 price_score
"""

from __future__ import annotations

import logging
from typing import Any

from src.agents.state import AgentState
from src.core.observability import observed_span, record_event
from src.skills.calculate_price_score import CalculatePriceScore
from src.skills.fetch_platform_prices import FetchPlatformPrices

logger = logging.getLogger(__name__)


async def price_agent_node(state: AgentState) -> dict[str, Any]:
    """Price Agent 节点：获取价格 → 计算评分"""
    candidates = state.get("candidates", [])
    if not candidates:
        logger.warning("Price Agent: no candidates to score")
        return {"price_scores": {}}

    intent = state.get("parsed_intent")
    budget_max = intent.budget_max if intent else None
    check_in = intent.check_in if intent else None
    check_out = intent.check_out if intent else None

    logger.info("Price Agent: scoring %d candidates", len(candidates))

    if not check_in or not check_out:
        logger.info("price.skipped_missing_dates")
        record_event(
            component="agent",
            operation="price_agent.skipped",
            status="degraded",
            summary="Price scoring skipped because dates are incomplete",
            fallback_reason="missing_dates",
            metrics={"candidate_count": len(candidates)},
        )
        return {
            "candidates": candidates,
            "price_scores": {},
            "price_scores_unavailable": True,
        }

    # 1. 补充多平台价格（传入日期以获取准确价格并过滤钟点房）
    fetch_skill = FetchPlatformPrices()
    with observed_span(
        "agent", "price_agent.fetch_prices", summary="Fetch platform prices"
    ) as span:
        span["candidate_count"] = len(candidates)
        candidates = await fetch_skill.execute(
            hotels=candidates,
            check_in=check_in,
            check_out=check_out,
        )

    # 2. 计算评分
    score_skill = CalculatePriceScore()
    with observed_span("agent", "price_agent.score", summary="Calculate price scores") as span:
        price_scores = await score_skill.execute(hotels=candidates, budget_max=budget_max)
        span["score_count"] = len(price_scores)

    logger.info("Price Agent: completed, scored %d hotels", len(price_scores))
    return {
        "candidates": candidates,  # 更新了 prices 的候选
        "price_scores": price_scores,
        "price_scores_unavailable": False,
    }
