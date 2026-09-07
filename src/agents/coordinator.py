"""Coordinator Agent — 理解用户意图，统筹全局

完整流程：意图解析 → 候选搜索 → 三路并行评分 → 汇总排序 → Top 10 推荐
"""

from __future__ import annotations

import logging
from typing import Any

from src.agents.state import AgentState
from src.core.observability import observed_span, record_event
from src.core.preference_service import PreferenceService
from src.core.profile_merge_service import ProfileMergeService
from src.core.settings import get_settings
from src.core.types import (
    ParsedIntent,
    Recommendation,
    Score,
    SearchStatus,
    TravelScenario,
)
from src.decision.service import RecommendationDecisionService
from src.skills.extract_hotel_info import ExtractHotelInfo
from src.skills.search_hotels_online import SearchHotelsOnline

logger = logging.getLogger(__name__)

preference_service = PreferenceService()
profile_merge_service = ProfileMergeService()


def _matched_factors_from_sources(merge_sources: dict[str, str]) -> dict[str, list[str]]:
    factors: dict[str, list[str]] = {"current_query": [], "user_profile": [], "default": []}
    for field, source in merge_sources.items():
        if source in factors:
            factors[source].append(field)
    return factors


def _build_recommendation_reason(matched_factors: dict[str, list[str]]) -> str:
    parts: list[str] = []
    if matched_factors.get("current_query"):
        parts.append("符合你本次搜索中明确提出的条件")
    if matched_factors.get("user_profile"):
        parts.append("同时匹配你保存的历史偏好")
    if not parts:
        parts.append("基于当前可用酒店信息综合排序")
    return "；".join(parts)


async def _merge_profile_into_intent(intent: ParsedIntent, user_id: str | None) -> dict[str, Any]:
    if not user_id:
        return {
            "parsed_intent": intent,
            "merged_intent": intent.model_dump(mode="json"),
            "merge_sources": {},
            "profile_used": False,
            "profile_error": False,
            "profile_error_message": None,
        }

    try:
        user_preferences = await preference_service.get_preferences(user_id)
    except Exception:
        logger.warning("Preference load failed for user %s, degrading", user_id, exc_info=True)
        merge_result = profile_merge_service.merge(intent, None, {})
        return {
            "parsed_intent": merge_result.merged_intent,
            "merged_intent": merge_result.merged_intent.model_dump(mode="json"),
            "merge_sources": merge_result.merge_sources,
            "profile_used": False,
            "profile_error": True,
            "profile_error_message": "读取用户偏好失败，已使用默认条件搜索",
        }

    merge_result = profile_merge_service.merge(intent, user_preferences, {})
    return {
        "parsed_intent": merge_result.merged_intent,
        "merged_intent": merge_result.merged_intent.model_dump(mode="json"),
        "merge_sources": merge_result.merge_sources,
        "profile_used": merge_result.profile_used,
        "profile_error": False,
        "profile_error_message": None,
    }


async def parse_intent_node(state: AgentState) -> dict[str, Any]:
    """节点：意图解析 — 将用户自然语言转为结构化约束"""
    raw_text = state["raw_text"]
    logger.info("Parsing intent for: %s", raw_text[:100])

    skill = ExtractHotelInfo()
    history = state.get("conversation_history")
    prev_intent = state.get("parsed_intent")
    if not prev_intent and history and history.latest_intent:
        prev_intent = history.latest_intent

    with observed_span("agent", "parse_intent", summary="Parse user intent") as span:
        span["input_length"] = len(raw_text)
        result = await skill.execute(user_input=raw_text, previous_intent=prev_intent)
        span["needs_clarification"] = bool(result.get("needs_clarification"))

    new_intent = result.get("parsed_intent")
    clarify_count = int(state.get("clarify_count", 0) or 0)

    # 合并后重新检查是否需要追问
    if new_intent and new_intent.is_complete:
        logger.info("intent.merge", extra={"parse_source": new_intent.parse_source})
        profile_payload = await _merge_profile_into_intent(new_intent, state.get("user_id"))
        merged_intent = profile_payload["parsed_intent"]
        return {
            **profile_payload,
            "previous_parsed_intent": prev_intent,
            "needs_clarification": False,
            "clarify_question": None,
            "clarify_count": 0,
            "scenario": merged_intent.scenario if merged_intent else TravelScenario.UNKNOWN,
            "status": SearchStatus.SEARCHING,
        }

    if result["needs_clarification"]:
        logger.info("intent.dispatch_blocked")
        return {
            "parsed_intent": new_intent,
            "previous_parsed_intent": prev_intent,
            "needs_clarification": True,
            "clarify_question": result["clarify_question"],
            "clarify_count": clarify_count + 1,
            "status": SearchStatus.CLARIFYING,
        }

    intent = new_intent
    if not intent:
        return {
            "parsed_intent": None,
            "previous_parsed_intent": prev_intent,
            "needs_clarification": False,
            "clarify_question": None,
            "clarify_count": 0,
            "scenario": TravelScenario.UNKNOWN,
            "status": SearchStatus.FAILED,
            "error": "No parsed intent available",
        }
    profile_payload = await _merge_profile_into_intent(intent, state.get("user_id"))
    merged_intent = profile_payload["parsed_intent"]
    return {
        **profile_payload,
        "previous_parsed_intent": prev_intent,
        "needs_clarification": False,
        "clarify_question": None,
        "clarify_count": 0,
        "scenario": merged_intent.scenario if merged_intent else TravelScenario.UNKNOWN,
        "status": SearchStatus.SEARCHING,
    }


async def search_candidates_node(state: AgentState) -> dict[str, Any]:
    """节点：候选搜索 — 搜索引擎获取酒店候选列表"""
    intent = state.get("parsed_intent")
    if not intent:
        return {
            "candidates": [],
            "status": SearchStatus.FAILED,
            "error": "No parsed intent available",
        }

    settings = get_settings()
    max_candidates = settings.agents.max_candidates

    logger.info("Searching candidates for location: %s", intent.location)

    skill = SearchHotelsOnline()
    with observed_span("agent", "search_candidates", summary="Search hotel candidates") as span:
        span["max_candidates"] = max_candidates
        candidates = await skill.execute(intent=intent, max_candidates=max_candidates)
        candidates = [hotel for hotel in candidates if hotel.identity_confidence >= 0.6]
        span["candidate_count"] = len(candidates)

    if not candidates:
        record_event(
            component="agent",
            operation="search_candidates.empty",
            status="degraded",
            summary="No candidate hotels found",
            metrics={"candidate_count": 0},
            fallback_reason="empty_candidate_search",
        )
        return {
            "candidates": [],
            "status": SearchStatus.COMPLETED,
            "recommendations": [],
        }

    return {
        "candidates": candidates,
        "status": SearchStatus.COMPLETED,
    }


def should_search(state: AgentState) -> str:
    """条件边：判断是否继续搜索还是需要追问

    Returns:
        "search" — 继续搜索
        "clarify" — 需要追问，终止流程
    """
    if state.get("needs_clarification", False):
        return "clarify"
    return "search"


async def aggregate_node(state: AgentState) -> dict[str, Any]:
    """Phase J：组合快照、个人匹配与推荐置信度，输出可重放 Top 10。"""
    from src.phase_k.nodes import phase_k_enforced

    candidates = (
        state.get("eligible_candidates", [])
        if phase_k_enforced()
        else state.get("candidates", [])
    )
    price_scores = state.get("price_scores", {})
    review_scores = state.get("review_scores", {})
    visual_scores = state.get("visual_scores", {})
    merge_sources = state.get("merge_sources", {})
    matched_factors = _matched_factors_from_sources(merge_sources)
    reason = _build_recommendation_reason(matched_factors)

    logger.info(
        "Aggregating scores: %d candidates, price=%d, review=%d, visual=%d",
        len(candidates),
        len(price_scores),
        len(review_scores),
        len(visual_scores),
    )

    if not candidates:
        return {
            "recommendations": [],
            "scores": [],
            "status": SearchStatus.COMPLETED,
        }

    intent = state.get("parsed_intent")
    if not intent:
        return {
            "recommendations": [],
            "scores": [],
            "status": SearchStatus.FAILED,
            "error": "No parsed intent available for decision",
        }

    service = RecommendationDecisionService()
    with observed_span("agent", "aggregate", summary="Aggregate recommendation scores") as span:
        span["candidate_count"] = len(candidates)
        span["price_score_count"] = len(price_scores)
        span["review_score_count"] = len(review_scores)
        span["visual_score_count"] = len(visual_scores)
        decisions = service.decide(
            candidates,
            intent,
            request_id=state.get("query_id"),
            session_id=state.get("session_id"),
            user_id=state.get("user_id"),
            degradation_by_hotel=state.get("degradation_by_hotel", {}),
            eligibility_by_hotel=state.get("eligibility_decisions", {}),
        )
        span["recommendation_count"] = len(decisions)

    hotel_map = {hotel.id: hotel for hotel in candidates}
    recommendations: list[Recommendation] = []
    for decision in decisions:
        hotel = hotel_map[decision.hotel_uid]
        score = Score(
            hotel_id=hotel.id,
            price_score=price_scores.get(hotel.id, 0.0),
            review_score=review_scores.get(hotel.id, 0.0),
            visual_score=visual_scores.get(hotel.id, 0.0),
            final_score=decision.confidence_adjusted_score,
        )
        specific_reason = reason
        if decision.matched_factors:
            specific_reason = "符合：" + "、".join(decision.matched_factors[:3])
        if decision.data_gaps:
            specific_reason += "；" + "、".join(decision.data_gaps[:2])
        recommendations.append(
            Recommendation(
                rank=decision.rank,
                hotel=hotel,
                score=score,
                reason=specific_reason,
                matched_factors=matched_factors,
                decision=decision,
                outbound_links=hotel.outbound_links,
            )
        )

    scores = [r.score for r in recommendations]

    logger.info("Aggregation complete: %d recommendations", len(recommendations))
    return {
        "recommendations": recommendations,
        "scores": scores,
        "status": SearchStatus.COMPLETED,
    }
