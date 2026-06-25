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
from src.core.scoring import rank_recommendations
from src.core.settings import get_settings
from src.core.types import (
    ParsedIntent,
    Recommendation,
    Score,
    SearchStatus,
    TravelScenario,
)
from src.skills.extract_hotel_info import ExtractHotelInfo
from src.skills.date_resolver import derive_check_out, shanghai_today
from src.skills.search_hotels_online import SearchHotelsOnline

logger = logging.getLogger(__name__)

MAX_CLARIFY_ROUNDS = 2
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


def _apply_default_dates_after_clarify_limit(intent: ParsedIntent) -> ParsedIntent:
    """追问达到上限后，为已有地点的搜索临时补今天入住、明天离店。"""
    today = shanghai_today().isoformat()
    check_in = intent.check_in or today
    nights = intent.nights or 1
    check_out = intent.check_out or derive_check_out(check_in, nights)
    return intent.model_copy(
        update={
            "check_in": check_in,
            "nights": nights,
            "check_out": check_out,
            "date_source": "system_default_after_clarify_limit",
        }
    ).with_core_defaults()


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
            "needs_clarification": False,
            "clarify_question": None,
            "clarify_count": 0,
            "scenario": merged_intent.scenario if merged_intent else TravelScenario.UNKNOWN,
            "status": SearchStatus.SEARCHING,
        }

    if result["needs_clarification"]:
        missing = result["clarify_question"].missing_fields if result.get("clarify_question") else []
        if (
            new_intent
            and new_intent.can_search_candidates
            and missing
            and missing[0] != "location"
            and clarify_count >= MAX_CLARIFY_ROUNDS
        ):
            logger.info("intent.clarify_limit_reached", extra={"missing_fields": missing})
            defaulted_intent = _apply_default_dates_after_clarify_limit(new_intent)
            profile_payload = await _merge_profile_into_intent(defaulted_intent, state.get("user_id"))
            merged_intent = profile_payload["parsed_intent"]
            return {
                **profile_payload,
                "needs_clarification": False,
                "clarify_question": None,
                "clarify_count": 0,
                "scenario": merged_intent.scenario,
                "status": SearchStatus.SEARCHING,
            }

        logger.info("intent.dispatch_blocked")
        return {
            "parsed_intent": new_intent,
            "needs_clarification": True,
            "clarify_question": result["clarify_question"],
            "clarify_count": clarify_count + 1,
            "status": SearchStatus.CLARIFYING,
        }

    intent = new_intent
    if not intent:
        return {
            "parsed_intent": None,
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
    """节点：汇总三路 Agent 评分，计算综合分，输出 Top 10 推荐"""
    candidates = state.get("candidates", [])
    price_scores = state.get("price_scores", {})
    review_scores = state.get("review_scores", {})
    visual_scores = state.get("visual_scores", {})
    scenario = state.get("scenario", TravelScenario.UNKNOWN)
    price_scores_unavailable = state.get("price_scores_unavailable", False)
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

    # 构建 Recommendation 列表
    recommendations: list[Recommendation] = []
    for hotel in candidates:
        score = Score(
            hotel_id=hotel.id,
            price_score=0.0 if price_scores_unavailable else price_scores.get(hotel.id, 50.0),
            review_score=review_scores.get(hotel.id, 50.0),
            visual_score=visual_scores.get(hotel.id, 50.0),
        )
        recommendations.append(
            Recommendation(
                rank=1,  # 占位值，rank_recommendations 会按综合分重新赋值
                hotel=hotel,
                score=score,
                reason=reason,
                matched_factors=matched_factors,
            )
        )

    # 排序 + Top K
    settings = get_settings()
    with observed_span("agent", "aggregate", summary="Aggregate recommendation scores") as span:
        span["candidate_count"] = len(candidates)
        span["price_score_count"] = len(price_scores)
        span["review_score_count"] = len(review_scores)
        span["visual_score_count"] = len(visual_scores)
        ranked = rank_recommendations(
            recommendations,
            scenario=scenario,
            top_k=settings.agents.top_k,
        )
        span["recommendation_count"] = len(ranked)

    scores = [r.score for r in ranked]

    logger.info("Aggregation complete: %d recommendations", len(ranked))
    return {
        "recommendations": ranked,
        "scores": scores,
        "status": SearchStatus.COMPLETED,
    }
