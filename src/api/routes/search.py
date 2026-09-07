"""搜索推荐域路由 — POST /api/search, POST /api/search/clarify, GET /api/recommendations/{id}"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
from collections.abc import AsyncGenerator

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from fastapi.responses import StreamingResponse

from src.agents.graph import get_graph
from src.agents.state import AgentState
from src.api.routes.hotels import cache_hotel
from src.api.schemas.search_schema import (
    ClarifyRequest,
    ClarifyResponse,
    SearchRequest,
    SearchResponse,
)
from src.core.memory import MemoryManager
from src.core.observability import (
    hash_identifier,
    new_trace_id,
    observed_span,
    record_event,
    set_trace_context,
    text_digest,
)
from src.core.preference_service import PreferenceService
from src.core.session import SESSION_HEADER, get_or_create_session_id, get_store, new_session_id
from src.core.types import SearchStatus

logger = logging.getLogger(__name__)
router = APIRouter()
preference_service = PreferenceService()


# ── SSE 节点描述映射 ──────────────────────────────────────────────────────────

NODE_LABELS = {
    "input_security": ("🛡️", "正在校验请求边界..."),
    "parse_intent": ("🧠", "正在解析您的需求..."),
    "intent_v3": ("🧭", "正在合并多轮意图..."),
    "intent_action": ("🎯", "正在执行当前会话动作..."),
    "constraint_compile": ("📋", "正在编译必须条件..."),
    "search_candidates": ("🌐", "正在搜索候选酒店..."),
    "price_agent": ("💰", "价格分析中..."),
    "review_agent": ("💬", "口碑评论分析中..."),
    "visual_agent": ("🖼️", "图片风格识别中..."),
    "constraint_gate": ("🚦", "正在核验候选资格..."),
    "aggregate": ("📊", "正在聚合排序..."),
    "output_security": ("✅", "正在校验推荐事实..."),
}


# Phase F: 全局 MemoryManager 实例
def _get_memory_manager() -> MemoryManager:
    return MemoryManager(get_store())


QUERY_STATE_PREFIX = "query:"


def _query_state_key(query_id: str) -> str:
    return f"{QUERY_STATE_PREFIX}{query_id}"


def _save_query_state(session_id: str, query_id: str, state: AgentState) -> None:
    """Store transient search state inside the current session boundary."""
    get_store().set(session_id, _query_state_key(query_id), state)


def _load_query_state(session_id: str, query_id: str) -> AgentState | None:
    raw = get_store().get(session_id, _query_state_key(query_id))
    if raw is None:
        return None
    if isinstance(raw, dict):
        return raw
    logger.warning("Invalid query state for session %s query %s", session_id[:8], query_id)
    return None


def _resolve_user_id(user_id: str | None, session_id: str) -> str:
    """允许未登录用户；使用 session 派生匿名 ID，不保存原始设备标识。"""
    if not user_id:
        digest = hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:24]
        user_id = f"anon_{digest}"
    try:
        return preference_service.validate_user_id(user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _profile_payload(final_state: AgentState) -> dict:
    return {
        "profile_used": bool(final_state.get("profile_used", False)),
        "profile_error": bool(final_state.get("profile_error", False)),
        "profile_error_message": final_state.get("profile_error_message"),
        "merged_intent": final_state.get("merged_intent", {}),
        "merge_sources": final_state.get("merge_sources", {}),
    }


def _phase_k_payload(final_state: AgentState) -> dict:
    effective = final_state.get("effective_intent_v3")
    compilation = final_state.get("constraint_compilation")
    run_context = final_state.get("run_context")
    summary = {"required": [], "excluded": [], "preferred": [], "capability_gaps": []}
    if effective:
        summary["required"] = [item.field for item in effective.hard_requirement_candidates]
        summary["excluded"] = [item.field for item in effective.exclusion_candidates]
        summary["preferred"] = [item.field for item in effective.soft_preference_candidates]
    if compilation:
        summary["capability_gaps"] = list(compilation.capability_gaps)
        summary["policy_version"] = compilation.policy_version
    return {
        "phase_k_status": final_state.get("phase_k_status"),
        "run_id": getattr(run_context, "run_id", None),
        "constraint_summary": summary,
        "unverified_candidates": final_state.get("unverified_candidates", []),
        "intent_action": final_state.get("intent_action", {}),
    }


def _response_message(
    final_state: AgentState,
    candidates: list,
    recommendations: list,
) -> str:
    return final_state.get("action_message") or _build_result_message(
        candidates,
        recommendations,
        final_state.get("parsed_intent"),
    )


def _update_history_after_run(
    mm: MemoryManager,
    history,
    final_state: AgentState,
    recommendations: list,
) -> None:
    action = final_state.get("intent_action", {})
    if action:
        if action.get("type") != "reset_context":
            mm.append_action_summary(
                history,
                final_state.get("action_message") or "已完成当前会话操作。",
            )
    else:
        intent = final_state.get("parsed_intent")
        intent_v3 = final_state.get("effective_intent_v3")
        mm.append_assistant_summary(
            history,
            recommendations,
            intent,
            intent_v3=intent_v3.model_dump(mode="json") if intent_v3 else None,
        )
    mm.save(history)


@router.post("/search", response_model=SearchResponse)
async def search_hotels(
    request: SearchRequest,
    response: Response,
    x_session_id: str | None = Header(default=None, alias=SESSION_HEADER),
) -> SearchResponse:
    """提交酒店搜索需求（自然语言）"""
    query_id = uuid.uuid4().hex[:12]
    trace_id = new_trace_id()
    set_trace_context(trace_id=trace_id, query_id=query_id)
    logger.info("New search request [%s]: %s", query_id, request.query[:100])
    # 优先用 header 中的 session_id，其次用 body 中的
    session_id = (x_session_id or request.session_id or "").strip()
    if not session_id or len(session_id) < 16:
        session_id = new_session_id()
    user_id = _resolve_user_id(request.user_id, session_id)
    response.headers[SESSION_HEADER] = session_id
    record_event(
        component="api",
        operation="search.request",
        summary="Search request accepted",
        metrics={
            "query_digest": text_digest(request.query),
            "user_id_hash": hash_identifier(user_id),
        },
    )

    # Phase F: 加载会话记忆（容错：失败不阻断主流程）
    history = None
    mm = _get_memory_manager()
    if session_id:
        try:
            history = mm.get_or_create(session_id)
            mm.append_user_message(history, request.query)
            history = mm.truncate(history)
        except Exception:
            logger.warning(
                "Memory load failed for session %s, degrading", session_id[:8], exc_info=True
            )
            history = None

    # 构建初始状态
    initial_state: AgentState = {
        "raw_text": request.query,
        "user_id": user_id,
        "query_id": query_id,
        "session_id": session_id,
        "needs_clarification": False,
        "clarify_count": 0,
        "status": SearchStatus.PENDING,
        "candidates": [],
        "recommendations": [],
        "node_outcomes": [],
        "conversation_history": history,  # Phase F: 注入记忆
    }

    # 执行 Agent 图
    graph = get_graph()
    try:
        with observed_span("api", "search.graph", summary="Run LangGraph search") as span:
            final_state = await graph.ainvoke(initial_state)
            span["candidate_count"] = len(final_state.get("candidates", []))
            span["recommendation_count"] = len(final_state.get("recommendations", []))
    except Exception:
        logger.exception("Agent graph execution failed for [%s]", query_id)
        return SearchResponse(
            query_id=query_id,
            trace_id=trace_id,
            status="failed",
            message="搜索过程出错，请稍后重试。",
            profile_used=False,
            profile_error=True,
            profile_error_message="推荐链路暂时不可用",
        )

    # 缓存状态（供追问和后续查询使用）
    _save_query_state(session_id, query_id, final_state)

    terminal_status = final_state.get("status")
    if terminal_status in {
        SearchStatus.SECURITY_BLOCKED,
        SearchStatus.UNSUPPORTED_SCOPE,
        SearchStatus.CONSTRAINT_CONFLICT,
        SearchStatus.FAILED,
    } and not final_state.get("needs_clarification"):
        return SearchResponse(
            query_id=query_id,
            trace_id=trace_id,
            status=str(getattr(terminal_status, "value", terminal_status)),
            message=final_state.get("error") or "请求未能安全完成，请调整条件后重试。",
            **_profile_payload(final_state),
            **_phase_k_payload(final_state),
        )

    # 需要追问
    if final_state.get("needs_clarification"):
        clarify = final_state.get("clarify_question")
        record_event(
            component="api",
            operation="search.clarifying",
            status="degraded",
            summary="Search needs clarification",
            metrics={"candidate_count": len(final_state.get("candidates", []))},
        )
        return SearchResponse(
            query_id=query_id,
            trace_id=trace_id,
            status="clarifying",
            message=clarify.question if clarify else "请补充更多信息",
            **_profile_payload(final_state),
            **_phase_k_payload(final_state),
        )

    # 返回三路评分后的推荐结果
    candidates = final_state.get("candidates", [])
    recommendations = final_state.get("recommendations", [])

    # Phase F: 将结果写回会话记忆（容错）
    if history and session_id:
        try:
            _update_history_after_run(mm, history, final_state, recommendations)
        except Exception:
            logger.warning("Memory save failed for session %s", session_id[:8], exc_info=True)

    # 将酒店写入 session 缓存，供 /api/hotels/{id} 后续查询
    cached_ids: set[str] = set()
    for rec in recommendations:
        if rec.hotel.id not in cached_ids:
            cache_hotel(session_id, rec.hotel.id, rec.hotel.model_dump(mode="json"))
            cached_ids.add(rec.hotel.id)
    for hotel in candidates:
        if hotel.id not in cached_ids:
            cache_hotel(session_id, hotel.id, hotel.model_dump(mode="json"))
            cached_ids.add(hotel.id)
    if cached_ids:
        logger.info("Cached %d hotels into session %s...", len(cached_ids), session_id[:8])
    record_event(
        component="api",
        operation="search.completed",
        summary="Search response completed",
        metrics={
            "candidate_count": len(candidates),
            "recommendation_count": len(recommendations),
            "cached_count": len(cached_ids),
        },
    )

    return SearchResponse(
        query_id=query_id,
        trace_id=trace_id,
        status="completed",
        message=_response_message(final_state, candidates, recommendations),
        **_intent_date_payload(final_state.get("parsed_intent")),
        **_profile_payload(final_state),
        **_phase_k_payload(final_state),
        recommendations=recommendations,
    )


@router.post("/search/clarify", response_model=ClarifyResponse)
async def clarify_search(
    request: ClarifyRequest,
    response: Response,
    x_session_id: str | None = Header(default=None, alias=SESSION_HEADER),
) -> ClarifyResponse:
    """澄清追问交互 — 用户回答追问后，补充信息重新搜索"""
    trace_id = new_trace_id()
    set_trace_context(trace_id=trace_id, query_id=request.query_id)
    record_event(
        component="api",
        operation="search.clarify_request",
        summary="Clarify request accepted",
        metrics={"answer_digest": text_digest(request.answer)},
    )
    session_id = (x_session_id or "").strip()
    if not session_id or len(session_id) < 16:
        session_id = new_session_id()
    response.headers[SESSION_HEADER] = session_id
    prev_state = _load_query_state(session_id, request.query_id)
    if not prev_state:
        raise HTTPException(status_code=404, detail=f"Query {request.query_id} not found")

    # 保留上次解析的部分意图，避免重新解析时丢失上下文
    prev_intent = prev_state.get("parsed_intent")
    history = prev_state.get("conversation_history")
    if history:
        try:
            _get_memory_manager().append_user_message(history, request.answer)
        except Exception:
            logger.warning("Clarify memory append failed", exc_info=True)

    initial_state: AgentState = {
        "raw_text": request.answer,
        "user_id": prev_state.get("user_id"),
        "query_id": request.query_id,
        "session_id": session_id,
        "parsed_intent": prev_intent,
        "effective_intent_v3": prev_state.get("effective_intent_v3"),
        "needs_clarification": False,
        "clarify_count": prev_state.get("clarify_count", 0),
        "status": SearchStatus.PENDING,
        "candidates": [],
        "recommendations": [],
        "node_outcomes": [],
        "conversation_history": history,
    }

    graph = get_graph()
    try:
        with observed_span(
            "api", "search.clarify_graph", summary="Run clarify LangGraph search"
        ) as span:
            final_state = await graph.ainvoke(initial_state)
            span["candidate_count"] = len(final_state.get("candidates", []))
            span["recommendation_count"] = len(final_state.get("recommendations", []))
    except Exception:
        logger.exception("Clarify re-search failed for [%s]", request.query_id)
        return ClarifyResponse(
            query_id=request.query_id,
            trace_id=trace_id,
            status="failed",
            message="追问后重新搜索失败，请稍后重试。",
            profile_used=False,
            profile_error=True,
            profile_error_message="推荐链路暂时不可用",
        )

    _save_query_state(session_id, request.query_id, final_state)

    terminal_status = final_state.get("status")
    if terminal_status in {
        SearchStatus.SECURITY_BLOCKED,
        SearchStatus.UNSUPPORTED_SCOPE,
        SearchStatus.CONSTRAINT_CONFLICT,
        SearchStatus.FAILED,
    } and not final_state.get("needs_clarification"):
        return ClarifyResponse(
            query_id=request.query_id,
            trace_id=trace_id,
            status=str(getattr(terminal_status, "value", terminal_status)),
            message=final_state.get("error") or "请求未能安全完成，请调整条件后重试。",
            **_profile_payload(final_state),
            **_phase_k_payload(final_state),
        )

    if final_state.get("needs_clarification"):
        clarify = final_state.get("clarify_question")
        return ClarifyResponse(
            query_id=request.query_id,
            trace_id=trace_id,
            status="clarifying",
            message=clarify.question if clarify else "仍需更多信息",
            **_profile_payload(final_state),
            **_phase_k_payload(final_state),
        )

    candidates = final_state.get("candidates", [])
    recommendations = final_state.get("recommendations", [])

    if history and session_id:
        try:
            mm = _get_memory_manager()
            _update_history_after_run(mm, history, final_state, recommendations)
        except Exception:
            logger.warning(
                "Clarify memory save failed for session %s", session_id[:8], exc_info=True
            )

    # 将酒店写入 session 缓存，供 /api/hotels/{id} 后续查询
    cached_ids: set[str] = set()
    for rec in recommendations:
        if rec.hotel.id not in cached_ids:
            cache_hotel(session_id, rec.hotel.id, rec.hotel.model_dump(mode="json"))
            cached_ids.add(rec.hotel.id)
    for hotel in candidates:
        if hotel.id not in cached_ids:
            cache_hotel(session_id, hotel.id, hotel.model_dump(mode="json"))
            cached_ids.add(hotel.id)
    if cached_ids:
        logger.info(
            "Cached %d hotels into session %s... (clarify)", len(cached_ids), session_id[:8]
        )
    record_event(
        component="api",
        operation="search.clarify_completed",
        summary="Clarify response completed",
        metrics={
            "candidate_count": len(candidates),
            "recommendation_count": len(recommendations),
            "cached_count": len(cached_ids),
        },
    )

    return ClarifyResponse(
        query_id=request.query_id,
        trace_id=trace_id,
        status="completed",
        message=_response_message(final_state, candidates, recommendations),
        **_intent_date_payload(final_state.get("parsed_intent")),
        **_profile_payload(final_state),
        **_phase_k_payload(final_state),
        recommendations=recommendations,
    )


@router.get("/recommendations/{query_id}")
async def get_recommendations(
    query_id: str,
    sid: str = Depends(get_or_create_session_id),
) -> dict:
    """获取推荐结果 Top 10"""
    state = _load_query_state(sid, query_id)
    if not state:
        raise HTTPException(status_code=404, detail=f"Query {query_id} not found")

    candidates = state.get("candidates", [])
    recommendations = state.get("recommendations", [])

    return {
        "query_id": query_id,
        "status": state.get("status", "unknown"),
        "total_candidates": len(candidates),
        "recommendations": [
            r.model_dump() if hasattr(r, "model_dump") else r for r in recommendations
        ],
    }


def _build_result_message(candidates: list, recommendations: list, intent=None) -> str:
    """统一构造搜索完成文案，避免无数据时伪造结果。"""
    if not candidates and not recommendations:
        return "当前仅支持南昌发布目录，或暂未找到可确认身份的酒店，请调整条件后重试。"

    if candidates and not recommendations:
        return (
            f"找到 {len(candidates)} 家候选酒店，但当前证据快照不足，暂不生成强推荐或伪造中性分。"
        )

    candidate_count = len(candidates) or len(recommendations)
    message = f"找到 {candidate_count} 家候选酒店，推荐 Top {len(recommendations)}"
    return message


def _intent_date_payload(intent=None) -> dict:
    """把结果日期来源结构化返回给前端，便于展示默认日期提示。"""
    return {
        "check_in": getattr(intent, "check_in", None),
        "check_out": getattr(intent, "check_out", None),
        "date_source": getattr(intent, "date_source", None),
    }


# ── SSE 流式搜索端点 ─────────────────────────────────────────────────────────


def _sse(event: str, data: dict) -> str:
    """格式化 SSE 消息"""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


async def _stream_search(
    query: str,
    user_id: str | None,
    session_id: str,
) -> AsyncGenerator[str, None]:
    """LangGraph 流式执行 + SSE 事件推送

    完成后将所有候选酒店写入当前 session 的缓存，供后续 /api/hotels/{id} 使用。
    """
    query_id = uuid.uuid4().hex[:12]
    trace_id = new_trace_id()
    set_trace_context(trace_id=trace_id, query_id=query_id)
    record_event(
        component="api",
        operation="search.stream_request",
        summary="Stream search request accepted",
        metrics={"query_digest": text_digest(query), "user_id_hash": hash_identifier(user_id)},
    )

    # Phase F: 加载会话记忆（容错）
    history = None
    mm = _get_memory_manager()
    try:
        history = mm.get_or_create(session_id)
        mm.append_user_message(history, query)
        history = mm.truncate(history)
    except Exception:
        logger.warning("Stream memory load failed for session %s", session_id[:8], exc_info=True)
        history = None

    # 起始消息
    yield _sse("start", {"query_id": query_id, "trace_id": trace_id, "query": query})
    await asyncio.sleep(0.05)

    initial_state: AgentState = {
        "raw_text": query,
        "user_id": user_id,
        "query_id": query_id,
        "session_id": session_id,
        "needs_clarification": False,
        "clarify_count": 0,
        "status": SearchStatus.PENDING,
        "candidates": [],
        "recommendations": [],
        "node_outcomes": [],
        "conversation_history": history,  # Phase F: 注入记忆
    }

    graph = get_graph()
    final_state: AgentState = {}
    seen_nodes: set[str] = set()

    try:
        # LangGraph astream 在每个节点完成后 yield 一次
        async for chunk in graph.astream(initial_state):
            for node_name, node_state in chunk.items():
                if node_name in seen_nodes:
                    continue
                seen_nodes.add(node_name)

                icon, label = NODE_LABELS.get(node_name, ("⚙️", node_name))

                # 节点完成事件 + 关键 metric
                detail = ""
                if node_name == "parse_intent":
                    intent = node_state.get("parsed_intent")
                    if intent:
                        parts = []
                        if getattr(intent, "city", None):
                            parts.append(intent.city)
                        if getattr(intent, "budget_max", None):
                            parts.append(f"≤¥{intent.budget_max}")
                        if getattr(intent, "scenario", None):
                            parts.append(str(intent.scenario))
                        if parts:
                            detail = "已识别：" + " / ".join(parts)
                elif node_name == "search_candidates":
                    cnt = len(node_state.get("candidates", []))
                    detail = f"找到 {cnt} 家候选酒店"
                elif node_name in ("price_agent", "review_agent", "visual_agent"):
                    detail = "完成"
                elif node_name == "aggregate":
                    cnt = len(node_state.get("recommendations", []))
                    detail = f"产出 Top {cnt} 推荐"

                yield _sse(
                    "step",
                    {
                        "node": node_name,
                        "icon": icon,
                        "label": label,
                        "detail": detail,
                    },
                )

                # 累积最终状态
                final_state.update(node_state)
                await asyncio.sleep(0.05)

    except Exception:
        logger.exception("Stream search failed")
        yield _sse("error", {"trace_id": trace_id, "message": "搜索链路未能安全完成，请稍后重试。"})
        return

    # 缓存状态供后续追问
    _save_query_state(session_id, query_id, final_state)

    if final_state.get("status") in {
        SearchStatus.SECURITY_BLOCKED,
        SearchStatus.UNSUPPORTED_SCOPE,
        SearchStatus.CONSTRAINT_CONFLICT,
        SearchStatus.FAILED,
    } and not final_state.get("needs_clarification"):
        yield _sse(
            "error",
            {
                "query_id": query_id,
                "trace_id": trace_id,
                "status": str(
                    getattr(final_state.get("status"), "value", final_state.get("status"))
                ),
                "message": final_state.get("error") or "请求未能安全完成。",
            },
        )
        return

    # 追问分支
    if final_state.get("needs_clarification"):
        clarify = final_state.get("clarify_question")
        yield _sse(
            "clarify",
            {
                "query_id": query_id,
                "trace_id": trace_id,
                "question": clarify.question if clarify else "请补充更多信息",
            },
        )
        return

    # 推荐结果
    candidates = final_state.get("candidates", [])
    recommendations = final_state.get("recommendations", [])

    # Phase F: 将结果写回会话记忆（容错）
    if history:
        try:
            _update_history_after_run(mm, history, final_state, recommendations)
        except Exception:
            logger.warning(
                "Stream memory save failed for session %s", session_id[:8], exc_info=True
            )

    # 将最终酒店写入 session 缓存，供 /api/hotels/{id} 后续查询
    cached_ids: set[str] = set()
    for rec in recommendations:
        if rec.hotel.id not in cached_ids:
            cache_hotel(session_id, rec.hotel.id, rec.hotel.model_dump(mode="json"))
            cached_ids.add(rec.hotel.id)
    # 顺带把完整候选也缓一份（用户可能要比较非 Top 10 的酒店）
    for hotel in candidates:
        if hotel.id not in cached_ids:
            cache_hotel(session_id, hotel.id, hotel.model_dump(mode="json"))
            cached_ids.add(hotel.id)
    logger.info("Cached %d hotels into session %s...", len(cached_ids), session_id[:8])
    record_event(
        component="api",
        operation="search.stream_completed",
        summary="Stream search completed",
        metrics={
            "candidate_count": len(candidates),
            "recommendation_count": len(recommendations),
            "cached_count": len(cached_ids),
        },
    )

    yield _sse(
        "result",
        {
            "query_id": query_id,
            "trace_id": trace_id,
            "count": len(recommendations),
            "message": _response_message(final_state, candidates, recommendations),
            **_intent_date_payload(final_state.get("parsed_intent")),
            **_profile_payload(final_state),
            **_phase_k_payload(final_state),
            "recommendations": [r.model_dump(mode="json") for r in recommendations],
        },
    )
    yield _sse("done", {})


@router.post("/search/stream")
async def search_stream(
    request: SearchRequest,
    x_session_id: str | None = Header(default=None, alias=SESSION_HEADER),
):
    """流式搜索（SSE）— 实时推送 Agent 执行进度

    客户端通过 `X-Session-Id` 头绑定会话；首次访问若缺失，服务端生成并通过响应头回传，
    前端需保存到 localStorage 以便后续 /api/hotels/{id} 等接口复用同一 session。
    """
    sid = (x_session_id or "").strip()
    if not sid or len(sid) < 16:
        sid = new_session_id()
    user_id = _resolve_user_id(request.user_id, sid)
    logger.info("Stream search [sid=%s...]: %s", sid[:8], request.query[:100])

    return StreamingResponse(
        _stream_search(request.query, user_id, sid),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # 禁用 Nginx 缓冲
            "Connection": "keep-alive",
            SESSION_HEADER: sid,  # 首次访问回传 session_id
        },
    )
