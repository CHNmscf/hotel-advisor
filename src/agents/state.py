"""Agent 共享状态定义 — LangGraph TypedDict

所有 Agent 节点通过读写此状态进行协作，
Coordinator 写入候选列表，子 Agent 写入各自维度的评分。
"""

from __future__ import annotations

from typing import Any, Optional

from typing_extensions import Annotated, TypedDict

from src.core.memory import ConversationHistory
from src.core.types import (
    ClarifyQuestion,
    Hotel,
    ParsedIntent,
    Recommendation,
    Score,
    SearchStatus,
    TravelScenario,
)


def _merge_candidates(left: list[Hotel], right: list[Hotel]) -> list[Hotel]:
    """按 hotel.id 合并两个候选列表，字段层面保留两侧的 enrichment。

    LangGraph 并行节点（price_agent / visual_agent）会同时写回 candidates，
    此 reducer 让二者的 enrichment（prices / image_urls）都不丢失。
    """
    if not left:
        return right or []
    if not right:
        return left

    merged: dict[str, Hotel] = {h.id: h for h in left}
    for h in right:
        if h.id not in merged:
            merged[h.id] = h
            continue
        existing = merged[h.id]
        # 合并价格：按 (platform, room_type) 去重，后来者覆盖
        price_map = {(p.platform, p.room_type): p for p in existing.prices}
        for p in h.prices:
            price_map[(p.platform, p.room_type)] = p
        # 合并图片：保序去重
        merged_images = list(dict.fromkeys(existing.image_urls + h.image_urls))
        merged[h.id] = existing.model_copy(
            update={
                "prices": list(price_map.values()),
                "image_urls": merged_images,
                # 两侧都可能更新评分/标签，取非空者
                "tags": list(dict.fromkeys(existing.tags + h.tags)),
            }
        )
    return list(merged.values())


class AgentState(TypedDict, total=False):
    """Multi-Agent 系统的共享状态"""

    # ── 用户输入 ──
    raw_text: str                           # 用户原始输入
    user_id: Optional[str]                  # 用户 ID
    rag_role: str                           # RAG 检索角色（默认 user，仅由后端可信上下文写入）

    # ── 意图解析结果 ──
    parsed_intent: Optional[ParsedIntent]   # 结构化约束
    scenario: TravelScenario                # 出行场景
    needs_clarification: bool               # 是否需要追问
    clarify_question: Optional[ClarifyQuestion]
    clarify_count: int                      # 连续追问次数，用于超限降级

    # ── 搜索结果 —— 并行节点会同时写入，需 reducer 合并 ──
    candidates: Annotated[list[Hotel], _merge_candidates]

    # ── 评分 ──
    price_scores: dict[str, float]          # hotel_id -> price_score
    price_scores_unavailable: bool          # 日期不完整时价格维度不可用
    review_scores: dict[str, float]         # hotel_id -> review_score
    visual_scores: dict[str, float]         # hotel_id -> visual_score
    scores: list[Score]                     # 综合评分列表

    # ── 会话记忆 (Phase F 新增) ──
    conversation_history: Optional[ConversationHistory]  # 当前会话的对话历史

    # ── 显式用户偏好合并结果 ──
    merged_intent: dict
    merge_sources: dict[str, str]
    profile_used: bool
    profile_error: bool
    profile_error_message: Optional[str]

    # ── 最终输出 ──
    recommendations: list[Recommendation]   # 排序后的推荐列表
    status: SearchStatus                    # 当前处理状态
    error: Optional[str]                    # 错误信息
