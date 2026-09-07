"""Harness wrapper and fixed policy allowlist for graph nodes."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from src.core.observability import current_trace_id
from src.core.settings import get_settings
from src.core.types import SearchStatus
from src.harness.models import AgentRunContext, NodePolicy, NodeStatus
from src.harness.node_runner import NodeRunner, create_run_context

_runner: NodeRunner | None = None


def get_node_runner() -> NodeRunner:
    global _runner
    if _runner is None:
        _runner = NodeRunner()
    return _runner


NODE_POLICIES = {
    "input_security": NodePolicy(node_name="input_security", timeout_ms=500),
    "parse_intent": NodePolicy(
        node_name="parse_intent",
        timeout_ms=5000,
        max_attempts=2,
        retryable=True,
        budget_resource="text_model",
        circuit_breaker_key="dashscope:text",
    ),
    "intent_v3": NodePolicy(node_name="intent_v3", timeout_ms=800),
    "intent_action": NodePolicy(
        node_name="intent_action",
        timeout_ms=1000,
        retryable=False,
        idempotent=False,
        reuse_checkpoint=False,
    ),
    "constraint_compile": NodePolicy(node_name="constraint_compile", timeout_ms=800),
    "search_candidates": NodePolicy(
        node_name="search_candidates",
        timeout_ms=8000,
        max_attempts=2,
        retryable=True,
        budget_resource="search",
        circuit_breaker_key="search:provider",
        fallback_action="empty_candidates",
    ),
    "price_agent": NodePolicy(
        node_name="price_agent",
        timeout_ms=5000,
        max_attempts=1,
        retryable=False,
        budget_resource="search",
        criticality="optional",
        fallback_action="price_unavailable",
    ),
    "review_agent": NodePolicy(
        node_name="review_agent",
        timeout_ms=2000,
        max_attempts=2,
        retryable=True,
        circuit_breaker_key="database:reputation",
        criticality="optional",
        fallback_action="snapshot_missing",
    ),
    "visual_agent": NodePolicy(
        node_name="visual_agent",
        timeout_ms=2000,
        max_attempts=2,
        retryable=True,
        circuit_breaker_key="database:visual",
        criticality="optional",
        fallback_action="snapshot_missing",
    ),
    "constraint_gate": NodePolicy(node_name="constraint_gate", timeout_ms=1200),
    "aggregate": NodePolicy(
        node_name="aggregate",
        timeout_ms=3000,
        max_attempts=1,
        retryable=False,
        idempotent=False,
        reuse_checkpoint=False,
    ),
    "output_security": NodePolicy(node_name="output_security", timeout_ms=1000),
}


def controlled_node(name: str, call: Callable) -> Callable:
    """Wrap a graph node while preserving its dict-in/dict-out contract."""

    async def wrapped(state: dict[str, Any]) -> dict[str, Any]:
        if not get_settings().harness.enabled:
            return await call(state)
        context = state.get("run_context")
        created_context = False
        if not isinstance(context, AgentRunContext):
            security = state.get("security_context")
            context = create_run_context(
                request_id=state.get("query_id") or "anonymous-request",
                trace_id=current_trace_id() or state.get("query_id") or "anonymous-trace",
                session_id=state.get("session_id") or "anonymous-session",
                security_context_ref=getattr(security, "input_digest", ""),
            )
            created_context = True
        execution = await get_node_runner().run(context, NODE_POLICIES[name], state, call)
        output = dict(execution.output)
        output["node_outcomes"] = [execution.outcome.model_dump(mode="json")]
        if created_context:
            output["run_context"] = context
        if execution.outcome.status is not NodeStatus.SUCCESS:
            if NODE_POLICIES[name].criticality == "critical":
                output.update(
                    {
                        "phase_k_status": "failed",
                        "status": SearchStatus.FAILED,
                        "error": f"受控节点 {name} 执行失败",
                        "recommendations": [],
                    }
                )
            else:
                output.setdefault("phase_k_status", "degraded")
        return output

    wrapped.__name__ = f"controlled_{name}"
    return wrapped
