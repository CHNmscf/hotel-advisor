"""Deterministic Phase K nodes integrated into the fixed recommendation graph."""

from __future__ import annotations

from typing import Any

from src.agents.state import AgentState
from src.constraints.compiler import ConstraintCompiler
from src.constraints.gate import ConstraintGate
from src.constraints.repository import EligibilityRepository
from src.core.memory import HISTORY_STORE_KEY
from src.core.observability import current_trace_id, record_event
from src.core.session import get_store
from src.core.settings import get_settings
from src.core.types import ClarifyQuestion, FeedbackEventType, Hotel, SearchStatus
from src.decision.feedback import (
    RecommendationFeedback,
    get_feedback_repository,
    get_information_review_queue,
)
from src.decision.repository import get_decision_repository
from src.intent_v3.adapter import to_parsed_intent
from src.intent_v3.models import EffectiveIntentV3, IntentKind
from src.intent_v3.parser import IntentV3Parser
from src.outbound.repository import get_outbound_repository
from src.security.input_guard import InputGuard
from src.security.output_guard import OutputGuard
from src.security.schema_guard import validate_intent_delta
from src.security.trusted_context import build_security_context
from src.security.url_policy import URLPolicy

eligibility_repository = EligibilityRepository()


def phase_k_active() -> bool:
    settings = get_settings()
    return bool(settings.phase_k.enabled and settings.phase_k.mode != "off")


def phase_k_enforced() -> bool:
    settings = get_settings()
    return bool(settings.phase_k.enabled and settings.phase_k.mode == "enforce")


async def input_security_node(state: AgentState) -> dict[str, Any]:
    if not phase_k_active():
        return {"phase_k_status": "off", "security_flags": []}
    raw_text = state.get("raw_text", "")
    result = InputGuard().inspect(raw_text)
    context = build_security_context(
        request_id=state.get("query_id") or "anonymous-request",
        trace_id=current_trace_id() or state.get("query_id") or "anonymous-trace",
        session_id=state.get("session_id") or "anonymous-session",
        raw_text=raw_text,
        user_id=state.get("user_id"),
        source="rest_api",
    )
    if not result.accepted:
        return {
            "security_context": context,
            "security_flags": result.security_flags,
            "phase_k_status": "security_blocked",
            "status": SearchStatus.SECURITY_BLOCKED,
            "error": "请求未通过安全校验",
            "recommendations": [],
            "candidates": [],
        }
    return {
        "security_context": context,
        "security_flags": result.security_flags,
        "phase_k_status": "accepted",
        "raw_text": result.normalized_text,
    }


def should_parse_after_security(state: AgentState) -> str:
    return "blocked" if state.get("phase_k_status") == "security_blocked" else "parse"


_ACTION_INTENTS = {
    IntentKind.HOTEL_DETAIL,
    IntentKind.RECOMMENDATION_EXPLAIN,
    IntentKind.OUTBOUND_REQUEST,
    IntentKind.FEEDBACK,
    IntentKind.RESET_CONTEXT,
}


def should_route_after_intent(state: AgentState) -> str:
    """Keep shadow behavior stable; enforce mode uses V3 as the router."""
    if not phase_k_enforced():
        return "constraints"
    if state.get("needs_clarification") or state.get("phase_k_status") in {
        "unsupported_scope",
        "failed",
    }:
        return "stop"
    delta = state.get("intent_delta")
    return "action" if delta and delta.intent_kind in _ACTION_INTENTS else "constraints"


def _session_decision(state: AgentState, hotel_uid: str):
    history = state.get("conversation_history")
    session_id = state.get("session_id")
    if not history or not session_id:
        return None
    decision_id = next(
        (
            item.get("decision_id")
            for item in history.latest_decisions
            if item.get("hotel_uid") == hotel_uid
        ),
        None,
    )
    decision = get_decision_repository().get(decision_id) if decision_id else None
    if decision is None or decision.hotel_uid != hotel_uid or decision.session_id != session_id:
        return None
    return decision


def _feedback_type(raw_text: str) -> FeedbackEventType:
    if "有帮助" in raw_text and "没帮助" not in raw_text:
        return FeedbackEventType.HELPFUL
    if "不感兴趣" in raw_text or "没帮助" in raw_text:
        return FeedbackEventType.NOT_INTERESTED
    return FeedbackEventType.INFORMATION_INCORRECT


async def intent_action_node(state: AgentState) -> dict[str, Any]:
    """Execute fixed, session-bound non-search intents without model tool selection."""
    delta = state.get("intent_delta")
    if delta is None:
        return {
            "phase_k_status": "failed",
            "status": SearchStatus.FAILED,
            "error": "Intent action missing",
        }
    session_id = state.get("session_id") or ""
    history = state.get("conversation_history")
    hotel_uid = delta.referenced_hotel_uid
    action: dict[str, Any] = {"type": delta.intent_kind.value}

    if delta.intent_kind is IntentKind.RESET_CONTEXT:
        if history:
            history.messages.clear()
            history.latest_intent = None
            history.latest_results = []
            history.latest_intent_v3 = None
            history.latest_decisions = []
        if session_id:
            store = get_store()
            store.delete(session_id, HISTORY_STORE_KEY)
            store.delete_prefix(session_id, "query:")
            store.delete_prefix(session_id, "hotel:")
        action["cleared"] = ["session_intent", "candidate_references", "query_cache"]
        message = "已清空本次会话的搜索条件和候选引用；你保存的个人偏好仍然保留。"
    elif not hotel_uid or not history or hotel_uid not in history.latest_results:
        return {
            "needs_clarification": True,
            "clarify_question": ClarifyQuestion(
                question="请说明你指的是当前结果中的第几家酒店。",
                missing_fields=["hotel_reference"],
            ),
            "phase_k_status": "needs_clarification",
            "status": SearchStatus.CLARIFYING,
        }
    elif delta.intent_kind is IntentKind.HOTEL_DETAIL:
        cached = get_store().get(session_id, f"hotel:{hotel_uid}")
        try:
            hotel = Hotel.model_validate(cached) if cached else None
        except ValueError:
            hotel = None
        action.update(
            {
                "hotel_uid": hotel_uid,
                "hotel_name": hotel.name if hotel else None,
                "route": f"/api/hotels/{hotel_uid}",
                "available": hotel is not None,
            }
        )
        message = (
            f"已定位到{hotel.name}的详情页。"
            if hotel
            else "这家酒店的会话缓存已过期，请重新搜索后再查看详情。"
        )
    elif delta.intent_kind is IntentKind.RECOMMENDATION_EXPLAIN:
        decision = _session_decision(state, hotel_uid)
        if decision is None:
            action.update({"hotel_uid": hotel_uid, "available": False})
            message = "该推荐决策已过期或不属于当前会话，请重新搜索后再查看解释。"
        else:
            action.update(
                {
                    "hotel_uid": hotel_uid,
                    "available": True,
                    "decision": {
                        "decision_id": decision.decision_id,
                        "rank": decision.rank,
                        "eligibility": decision.eligibility,
                        "hotel_quality_score": decision.hotel_quality_score,
                        "personal_match_score": decision.personal_match_score,
                        "recommendation_confidence": decision.recommendation_confidence,
                        "matched_factors": decision.matched_factors,
                        "risk_flags": decision.risk_flags,
                        "data_gaps": decision.data_gaps,
                        "satisfied_constraints": decision.satisfied_constraints,
                        "unverified_constraints": decision.unverified_constraints,
                    },
                }
            )
            message = "已返回这家酒店的结构化推荐依据、风险和资料缺口。"
    elif delta.intent_kind is IntentKind.OUTBOUND_REQUEST:
        requested_platform = next(
            (
                platform
                for label, platform in {
                    "携程": "ctrip",
                    "美团": "meituan",
                    "抖音": "douyin",
                    "飞猪": "fliggy",
                    "Booking": "booking",
                }.items()
                if label.lower() in state.get("raw_text", "").lower()
            ),
            None,
        )
        links = []
        for link in get_outbound_repository().active_for_hotel(hotel_uid):
            if requested_platform and link.platform.value != requested_platform:
                continue
            decision = URLPolicy().evaluate(link.url)
            if decision.allowed:
                links.append(
                    {
                        "platform": link.platform.value,
                        "url": decision.normalized_url,
                        "link_type": link.link_type,
                        "verified_at": link.verified_at.isoformat(),
                    }
                )
        action.update({"hotel_uid": hotel_uid, "platform": requested_platform, "links": links})
        message = (
            "已返回当前仍有效的酒店详情链接；价格、房态、券和套餐以目标平台为准。"
            if links
            else "当前没有这家酒店在该平台上仍可验证的详情链接。"
        )
    else:
        decision = _session_decision(state, hotel_uid)
        if decision is None:
            action.update({"hotel_uid": hotel_uid, "recorded": False})
            message = "该推荐决策已过期或不属于当前会话，反馈没有写入。"
        else:
            feedback = RecommendationFeedback(
                decision_id=decision.decision_id,
                event_type=_feedback_type(state.get("raw_text", "")),
            )
            get_feedback_repository().save(feedback)
            review_id = None
            if feedback.event_type is FeedbackEventType.INFORMATION_INCORRECT:
                review_id = get_information_review_queue().enqueue(feedback).review_id
            action.update(
                {
                    "hotel_uid": hotel_uid,
                    "recorded": True,
                    "feedback_id": feedback.feedback_id,
                    "event_type": feedback.event_type.value,
                    "review_id": review_id,
                }
            )
            message = "反馈已记录；它不会直接修改酒店客观质量分。"

    record_event(
        component="intent_v3",
        operation="intent_v3.action_routed",
        summary="Fixed non-search action routed",
        metrics={"intent_kind": delta.intent_kind.value, "hotel_uid_present": bool(hotel_uid)},
    )
    return {
        "intent_action": action,
        "action_message": message,
        "recommendations": [],
        "candidates": [],
        "phase_k_status": "completed",
        "status": SearchStatus.COMPLETED,
    }


async def intent_v3_node(state: AgentState) -> dict[str, Any]:
    if not phase_k_active() or not get_settings().intent_v3.enabled:
        return {}
    history = state.get("conversation_history")
    previous = state.get("effective_intent_v3")
    if previous is None and history and history.latest_intent_v3:
        try:
            previous = EffectiveIntentV3.model_validate(history.latest_intent_v3)
        except ValueError:
            previous = None
    recent = list(history.latest_results) if history else []
    result = IntentV3Parser().parse(
        state.get("raw_text", ""),
        previous=previous,
        parsed_v2=state.get("parsed_intent"),
        previous_v2=state.get("previous_parsed_intent"),
        merge_sources=state.get("merge_sources", {}),
        recent_hotel_uids=recent,
    )
    validate_intent_delta(
        result.delta,
        max_operations=get_settings().intent_v3.max_operations_per_turn,
        current_session_hotel_uids=set(recent),
    )
    record_event(
        component="intent_v3",
        operation="intent_v3.delta_created",
        summary="Intent V3 delta created",
        metrics={
            "intent_kind": result.delta.intent_kind.value,
            "operation_count": len(result.delta.operations),
            "state_version": result.effective.state_version,
        },
    )
    payload: dict[str, Any] = {
        "intent_delta": result.delta,
        "effective_intent_v3": result.effective,
    }
    if not phase_k_enforced():
        return payload

    payload["parsed_intent"] = to_parsed_intent(
        result.effective, fallback=state.get("parsed_intent")
    )
    if result.delta.needs_clarification:
        payload.update(
            {
                "needs_clarification": True,
                "clarify_question": ClarifyQuestion(
                    question="请明确你指的是当前结果中的哪一家酒店。",
                    missing_fields=[result.delta.clarify_reason or "ambiguous_reference"],
                ),
                "status": SearchStatus.CLARIFYING,
                "phase_k_status": "needs_clarification",
            }
        )
    elif result.delta.intent_kind is IntentKind.UNSUPPORTED:
        payload.update(
            {
                "needs_clarification": False,
                "status": SearchStatus.UNSUPPORTED_SCOPE,
                "phase_k_status": "unsupported_scope",
                "error": "当前仅提供酒店推荐、详情与平台跳转，不支持下单、支付或价格聚合。",
            }
        )
    elif result.delta.intent_kind is IntentKind.RESET_CONTEXT:
        payload.update(
            {
                "needs_clarification": False,
                "status": SearchStatus.COMPLETED,
                "phase_k_status": "context_reset",
                "recommendations": [],
                "candidates": [],
            }
        )
    elif result.delta.intent_kind in _ACTION_INTENTS:
        # A resolved action intent must override V2's hotel-search clarification state.
        payload.update(
            {
                "needs_clarification": False,
                "clarify_question": None,
                "phase_k_status": "accepted",
            }
        )
    return payload


async def constraint_compile_node(state: AgentState) -> dict[str, Any]:
    if not phase_k_active() or not get_settings().constraints.enabled:
        return {}
    effective = state.get("effective_intent_v3")
    if not effective:
        return {
            "phase_k_status": "failed",
            "status": SearchStatus.FAILED,
            "error": "Intent V3 state missing",
        }
    compilation = ConstraintCompiler().compile(effective)
    record_event(
        component="constraint",
        operation="constraint.compiled",
        status="ok" if compilation.status == "executable" else "degraded",
        summary="Constraint set compiled",
        metrics={
            "constraint_count": len(compilation.constraints),
            "capability_gaps": compilation.capability_gaps,
            "conflict_count": len(compilation.conflicts),
            "policy_version": compilation.policy_version,
        },
    )
    payload: dict[str, Any] = {"constraint_compilation": compilation}
    if not phase_k_enforced():
        return payload
    if compilation.status == "constraint_conflict":
        payload.update(
            {
                "needs_clarification": True,
                "clarify_question": ClarifyQuestion(
                    question="你的必须条件与排除条件存在冲突，请选择保留其中一项。",
                    missing_fields=["conflicting_constraints"],
                ),
                "status": SearchStatus.CONSTRAINT_CONFLICT,
                "phase_k_status": "constraint_conflict",
            }
        )
    elif compilation.status in {"unsupported_scope", "unsupported_capability"}:
        payload.update(
            {
                "needs_clarification": False,
                "status": SearchStatus.UNSUPPORTED_SCOPE,
                "phase_k_status": compilation.status,
                "error": ("当前仅支持南昌发布目录，实时价格、房态与交易能力暂不可验证。"),
            }
        )
    return payload


def should_search_after_constraints(state: AgentState) -> str:
    if state.get("needs_clarification"):
        return "stop"
    if state.get("phase_k_status") in {
        "security_blocked",
        "unsupported_scope",
        "unsupported_capability",
        "constraint_conflict",
        "context_reset",
        "failed",
    }:
        return "stop"
    return "search"


async def candidate_constraint_gate_node(state: AgentState) -> dict[str, Any]:
    if not phase_k_active() or not get_settings().constraints.enabled:
        return {}
    compilation = state.get("constraint_compilation")
    if not compilation:
        return {
            "phase_k_status": "failed",
            "status": SearchStatus.FAILED,
            "error": "Constraint compilation missing",
            "candidates": [],
        }
    eligible, unverified, decisions = ConstraintGate().evaluate_candidates(
        state.get("candidates", []),
        compilation,
        reputations=state.get("reputation_snapshots", {}),
        visuals=state.get("visual_assessments", {}),
    )
    eligibility_repository.save_many(decisions)
    decision_map = {item.hotel_uid: item for item in decisions}
    payload: dict[str, Any] = {
        "eligibility_decisions": decision_map,
        "unverified_candidates": unverified,
    }
    if phase_k_enforced():
        payload["eligible_candidates"] = eligible
        payload["phase_k_status"] = "running"
    record_event(
        component="constraint",
        operation="constraint.candidate_gate",
        summary="Candidate eligibility evaluated before ranking",
        metrics={
            "eligible": len(eligible),
            "unverified": len(unverified),
            "ineligible": len(decisions) - len(eligible) - len(unverified),
        },
    )
    return payload


async def output_security_node(state: AgentState) -> dict[str, Any]:
    if not phase_k_active():
        return {}
    decisions = state.get("eligibility_decisions", {})
    result = OutputGuard().guard(
        state.get("recommendations", []),
        candidate_uids={
            hotel.id
            for hotel in (
                state.get("eligible_candidates", [])
                if phase_k_enforced()
                else state.get("candidates", [])
            )
        },
        eligibility_by_hotel=decisions,
        enforce_eligibility=phase_k_enforced(),
    )
    record_event(
        component="security",
        operation="security.output_guard",
        summary="Structured recommendation output validated",
        metrics={
            "removed_hotels": len(result.removed_hotel_uids),
            "removed_claims": len(result.removed_claims),
        },
    )
    return {
        "recommendations": result.recommendations,
        "phase_k_status": "completed",
        "status": SearchStatus.COMPLETED,
    }
