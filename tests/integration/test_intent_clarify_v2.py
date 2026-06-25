"""集成回归 — V2 多轮意图澄清合并"""

from __future__ import annotations

import pytest

from src.agents.coordinator import parse_intent_node
from src.core.types import ParsedIntent, SearchStatus


@pytest.mark.asyncio
async def test_nanchang_budget_then_today_then_one_night():
    first = await parse_intent_node({
        "raw_text": "南昌200元酒店",
        "needs_clarification": False,
        "status": SearchStatus.PENDING,
        "candidates": [],
        "recommendations": [],
    })

    assert first["needs_clarification"] is True
    assert first["clarify_question"].question == "请问您计划哪天入住？"
    assert first["parsed_intent"].location == "南昌"
    assert first["parsed_intent"].budget_max == 200

    second = await parse_intent_node({
        "raw_text": "今天",
        "parsed_intent": first["parsed_intent"],
        "needs_clarification": False,
        "status": SearchStatus.PENDING,
        "candidates": [],
        "recommendations": [],
    })

    assert second["needs_clarification"] is True
    assert second["clarify_question"].question == "请问您住几晚，或哪天离店？"
    assert second["parsed_intent"].location == "南昌"
    assert second["parsed_intent"].budget_max == 200
    assert second["parsed_intent"].check_in is not None

    third = await parse_intent_node({
        "raw_text": "住一晚",
        "parsed_intent": second["parsed_intent"],
        "needs_clarification": False,
        "status": SearchStatus.PENDING,
        "candidates": [],
        "recommendations": [],
    })

    assert third["needs_clarification"] is False
    assert third["status"] == SearchStatus.SEARCHING
    assert third["parsed_intent"].nights == 1
    assert third["parsed_intent"].check_out is not None


@pytest.mark.asyncio
async def test_clear_budget_after_complete_intent():
    first = await parse_intent_node({
        "raw_text": "南昌今天住一晚300以内",
        "needs_clarification": False,
        "status": SearchStatus.PENDING,
        "candidates": [],
        "recommendations": [],
    })

    second = await parse_intent_node({
        "raw_text": "不限预算",
        "parsed_intent": first["parsed_intent"],
        "needs_clarification": False,
        "status": SearchStatus.PENDING,
        "candidates": [],
        "recommendations": [],
    })

    assert second["needs_clarification"] is False
    assert second["parsed_intent"].budget_min is None
    assert second["parsed_intent"].budget_max is None


@pytest.mark.asyncio
async def test_change_city_keeps_dates_and_nights():
    first = await parse_intent_node({
        "raw_text": "南昌今天住一晚",
        "needs_clarification": False,
        "status": SearchStatus.PENDING,
        "candidates": [],
        "recommendations": [],
    })

    second = await parse_intent_node({
        "raw_text": "换成杭州",
        "parsed_intent": first["parsed_intent"],
        "needs_clarification": False,
        "status": SearchStatus.PENDING,
        "candidates": [],
        "recommendations": [],
    })

    assert second["needs_clarification"] is False
    assert second["parsed_intent"].location == "杭州"
    assert second["parsed_intent"].check_in == first["parsed_intent"].check_in
    assert second["parsed_intent"].nights == 1
    assert second["parsed_intent"].check_out == first["parsed_intent"].check_out


@pytest.mark.asyncio
async def test_clarify_limit_degrades_to_candidate_search_when_location_exists():
    result = await parse_intent_node({
        "raw_text": "便宜点",
        "parsed_intent": ParsedIntent(location="南昌", budget_max=200),
        "needs_clarification": False,
        "clarify_count": 2,
        "status": SearchStatus.PENDING,
        "candidates": [],
        "recommendations": [],
    })

    assert result["needs_clarification"] is False
    assert result["status"] == SearchStatus.SEARCHING
    assert result["clarify_count"] == 0
    assert result["parsed_intent"].location == "南昌"
    assert result["parsed_intent"].can_search_candidates is True
    assert result["parsed_intent"].can_fetch_prices is True
    assert result["parsed_intent"].check_in is not None
    assert result["parsed_intent"].check_out is not None
    assert result["parsed_intent"].nights == 1
    assert result["parsed_intent"].date_source == "system_default_after_clarify_limit"
