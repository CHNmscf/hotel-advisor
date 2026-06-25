"""Review Agent — 口碑评价检索与总结

职责：RAG 检索评价 → LLM 总结 → 输出 review_score
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from src.agents.state import AgentState
from src.core.observability import observed_span, record_event
from src.skills.rag_search_reviews import RAGSearchReviews
from src.skills.summarize_reviews import SummarizeReviews

logger = logging.getLogger(__name__)


async def review_agent_node(state: AgentState) -> dict[str, Any]:
    """Review Agent 节点：RAG 检索 → 评价总结 → review_score"""
    candidates = state.get("candidates", [])
    if not candidates:
        logger.warning("Review Agent: no candidates to score")
        return {"review_scores": {}}

    logger.info("Review Agent: scoring %d candidates", len(candidates))

    search_skill = RAGSearchReviews()
    summary_skill = SummarizeReviews()
    semaphore = asyncio.Semaphore(5)
    rag_role = state.get("rag_role", "user")

    async def _score_one(hotel):
        async with semaphore:
            reviews = await search_skill.execute(
                hotel_name=hotel.name,
                city=hotel.city,
                top_k=5,
                role=rag_role,
            )
            with observed_span("agent", "review_agent.summarize", summary="Summarize hotel reviews") as span:
                span["review_count"] = len(reviews)
                result = await summary_skill.execute(
                    hotel_name=hotel.name,
                    reviews=reviews,
                )
            return hotel.id, result["review_score"]

    tasks = [_score_one(h) for h in candidates]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    review_scores: dict[str, float] = {}
    for r in results:
        if isinstance(r, Exception):
            logger.warning("Review Agent failed for a hotel: %s", r)
            record_event(
                component="agent",
                operation="review_agent.hotel_failed",
                status="degraded",
                summary="Review score fell back for one hotel",
                fallback_reason="review_agent_exception",
                error_type=r.__class__.__name__,
                error_message=str(r),
            )
            continue
        review_scores[r[0]] = r[1]

    # 对未成功评分的酒店给降级分
    for hotel in candidates:
        if hotel.id not in review_scores:
            review_scores[hotel.id] = 50.0

    logger.info("Review Agent: completed, scored %d hotels", len(review_scores))
    return {"review_scores": review_scores}
