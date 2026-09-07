"""单元测试 — V2 价格 Agent 前置校验"""

from __future__ import annotations

import pytest

from src.agents.price_agent import price_agent_node
from src.core.types import Hotel, ParsedIntent


@pytest.mark.asyncio
async def test_price_agent_skips_fetch_without_complete_dates():
    hotel = Hotel(id="h1", name="测试酒店")
    result = await price_agent_node({
        "candidates": [hotel],
        "parsed_intent": ParsedIntent(location="南昌", check_in="2026-06-01"),
    })

    assert result["candidates"] == [hotel]
    assert result["price_scores"] == {}
    assert result["price_scores_unavailable"] is True
    assert hotel.prices == []
