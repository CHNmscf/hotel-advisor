"""search_hotels MCP Tool — 主推荐工具

接收自然语言查询，调用 Coordinator Agent 图，
返回 Top 10 酒店推荐的结构化 JSON。
"""

from __future__ import annotations

import json
import logging

from src.agents.graph import get_graph
from src.agents.state import AgentState
from src.core.types import SearchStatus

logger = logging.getLogger(__name__)

SEARCH_HOTELS_SCHEMA = {
    "description": (
        "根据用户的自然语言描述推荐酒店。"
        "支持地点、预算、风格偏好、出行场景等约束。"
        "返回 Top 10 推荐列表，包含价格、评价、风格三维评分。"
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "用户的酒店搜索需求描述，例如'上海外滩附近500以内现代简约风'",
            },
            "user_id": {
                "type": "string",
                "description": "用户 ID（可选，用于加载偏好）",
            },
        },
        "required": ["query"],
    },
}


async def handle_search_hotels(arguments: dict) -> str:
    """执行酒店搜索推荐"""
    query = arguments.get("query", "")
    user_id = arguments.get("user_id")

    if not query.strip():
        return json.dumps({"error": "query 不能为空"}, ensure_ascii=False)

    initial_state: AgentState = {
        "raw_text": query,
        "user_id": user_id,
        "needs_clarification": False,
        "status": SearchStatus.PENDING,
        "candidates": [],
        "recommendations": [],
        "price_scores": {},
        "review_scores": {},
        "visual_scores": {},
    }

    graph = get_graph()
    final_state = await graph.ainvoke(initial_state)

    # 需要追问
    if final_state.get("needs_clarification"):
        clarify = final_state.get("clarify_question")
        return json.dumps(
            {
                "status": "clarifying",
                "question": clarify.question if clarify else "请补充更多信息",
                "missing_fields": clarify.missing_fields if clarify else [],
            },
            ensure_ascii=False,
        )

    # 返回推荐
    recommendations = final_state.get("recommendations", [])
    result = {
        "status": "completed",
        "total_candidates": len(final_state.get("candidates", [])),
        "recommendations": [
            {
                "rank": rec.rank,
                "hotel": {
                    "name": rec.hotel.name,
                    "city": rec.hotel.city,
                    "address": rec.hotel.address,
                    "star": rec.hotel.star,
                    "rating": rec.hotel.rating,
                    "tags": rec.hotel.tags,
                    "min_price": rec.hotel.min_price,
                    "best_platform": rec.hotel.best_platform.value if rec.hotel.best_platform else None,
                    "prices": [
                        {
                            "platform": p.platform.value,
                            "room_type": p.room_type,
                            "price": p.price,
                        }
                        for p in rec.hotel.prices
                    ],
                },
                "score": {
                    "final": rec.score.final_score,
                    "price": rec.score.price_score,
                    "review": rec.score.review_score,
                    "visual": rec.score.visual_score,
                },
                "reason": rec.reason,
            }
            for rec in recommendations
        ],
    }

    return json.dumps(result, ensure_ascii=False, indent=2)
