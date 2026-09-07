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
)
from src.agents.price_agent import price_agent_node
from src.agents.review_agent import review_agent_node
from src.agents.state import AgentState
from src.agents.visual_agent import visual_agent_node
from src.phase_k.nodes import (
    candidate_constraint_gate_node,
    constraint_compile_node,
    input_security_node,
    intent_action_node,
    intent_v3_node,
    output_security_node,
    should_parse_after_security,
    should_route_after_intent,
    should_search_after_constraints,
)
from src.phase_k.runtime import controlled_node

logger = logging.getLogger(__name__)


def build_graph() -> StateGraph:
    """构建状态图；Phase J 默认关闭 Price Agent。"""
    from src.core.settings import get_settings

    price_enabled = get_settings().release_scope.price_aggregation
    graph = StateGraph(AgentState)

    # ── 注册节点 ──
    graph.add_node("input_security", controlled_node("input_security", input_security_node))
    graph.add_node("parse_intent", controlled_node("parse_intent", parse_intent_node))
    graph.add_node("intent_v3", controlled_node("intent_v3", intent_v3_node))
    graph.add_node("intent_action", controlled_node("intent_action", intent_action_node))
    graph.add_node(
        "constraint_compile",
        controlled_node("constraint_compile", constraint_compile_node),
    )
    graph.add_node(
        "search_candidates",
        controlled_node("search_candidates", search_candidates_node),
    )
    if price_enabled:
        graph.add_node("price_agent", controlled_node("price_agent", price_agent_node))
    graph.add_node("review_agent", controlled_node("review_agent", review_agent_node))
    graph.add_node("visual_agent", controlled_node("visual_agent", visual_agent_node))
    graph.add_node(
        "constraint_gate",
        controlled_node("constraint_gate", candidate_constraint_gate_node),
    )
    graph.add_node("aggregate", controlled_node("aggregate", aggregate_node))
    graph.add_node(
        "output_security",
        controlled_node("output_security", output_security_node),
    )

    # ── 入口 ──
    graph.set_entry_point("input_security")

    # ── 条件边：解析后决定搜索/追问 ──
    graph.add_conditional_edges(
        "input_security",
        should_parse_after_security,
        {
            "parse": "parse_intent",
            "blocked": END,
        },
    )
    graph.add_edge("parse_intent", "intent_v3")
    graph.add_conditional_edges(
        "intent_v3",
        should_route_after_intent,
        {
            "constraints": "constraint_compile",
            "action": "intent_action",
            "stop": END,
        },
    )
    graph.add_edge("intent_action", END)
    graph.add_conditional_edges(
        "constraint_compile",
        should_search_after_constraints,
        {"search": "search_candidates", "stop": END},
    )

    # ── 搜索后 fan-out 到三路 Agent ──
    if price_enabled:
        graph.add_edge("search_candidates", "price_agent")
    graph.add_edge("search_candidates", "review_agent")
    graph.add_edge("search_candidates", "visual_agent")

    # ── 三路汇聚到 aggregate ──
    if price_enabled:
        graph.add_edge("price_agent", "constraint_gate")
    graph.add_edge("review_agent", "constraint_gate")
    graph.add_edge("visual_agent", "constraint_gate")

    # ── aggregate → END ──
    graph.add_edge("constraint_gate", "aggregate")
    graph.add_edge("aggregate", "output_security")
    graph.add_edge("output_security", END)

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
