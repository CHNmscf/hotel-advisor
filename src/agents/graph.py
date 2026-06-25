"""LangGraph 图构建与编排 — Multi-Agent 状态图

Phase C 完整流程：
    START → parse_intent → (条件)
                            ├─ "search" → search_candidates → fan_out
                            │              ├─ price_agent  ─┐
                            │              ├─ review_agent ─┤→ aggregate → END
                            │              └─ visual_agent ─┘
                            └─ "clarify" → END
"""

from __future__ import annotations

import logging

from langgraph.graph import END, StateGraph

from src.agents.coordinator import (
    aggregate_node,
    parse_intent_node,
    search_candidates_node,
    should_search,
)
from src.agents.price_agent import price_agent_node
from src.agents.review_agent import review_agent_node
from src.agents.state import AgentState
from src.agents.visual_agent import visual_agent_node

logger = logging.getLogger(__name__)


def build_graph() -> StateGraph:
    """构建 Phase C 完整状态图（含三路并行评分）"""
    graph = StateGraph(AgentState)

    # ── 注册节点 ──
    graph.add_node("parse_intent", parse_intent_node)
    graph.add_node("search_candidates", search_candidates_node)
    graph.add_node("price_agent", price_agent_node)
    graph.add_node("review_agent", review_agent_node)
    graph.add_node("visual_agent", visual_agent_node)
    graph.add_node("aggregate", aggregate_node)

    # ── 入口 ──
    graph.set_entry_point("parse_intent")

    # ── 条件边：解析后决定搜索/追问 ──
    graph.add_conditional_edges(
        "parse_intent",
        should_search,
        {
            "search": "search_candidates",
            "clarify": END,
        },
    )

    # ── 搜索后 fan-out 到三路 Agent ──
    graph.add_edge("search_candidates", "price_agent")
    graph.add_edge("search_candidates", "review_agent")
    graph.add_edge("search_candidates", "visual_agent")

    # ── 三路汇聚到 aggregate ──
    graph.add_edge("price_agent", "aggregate")
    graph.add_edge("review_agent", "aggregate")
    graph.add_edge("visual_agent", "aggregate")

    # ── aggregate → END ──
    graph.add_edge("aggregate", END)

    return graph


def compile_graph():
    """编译图，返回可执行的 Runnable"""
    graph = build_graph()
    return graph.compile()


# 全局编译的图实例（懒加载）
_compiled_graph = None


def get_graph():
    """获取全局编译图单例"""
    global _compiled_graph
    if _compiled_graph is None:
        _compiled_graph = compile_graph()
    return _compiled_graph
