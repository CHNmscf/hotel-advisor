"""单元测试 — V2 平台价格过滤"""

from __future__ import annotations

import json

import pytest

from src.core.types import Hotel
from src.skills.fetch_platform_prices import FetchPlatformPrices


def test_parse_prices_filters_non_overnight_and_invalid_prices():
    skill = FetchPlatformPrices()
    prices = skill._parse_prices(json.dumps([
        {"platform": "ctrip", "room_type": "大床房", "price": 399},
        {"platform": "meituan", "room_type": "钟点房4小时", "price": 99},
        {"platform": "other", "room_type": "代金券", "price": 100},
        {"platform": "other", "room_type": "标准间", "price": 0},
        {"platform": "other", "room_type": "标准间", "price": None},
    ], ensure_ascii=False))

    assert len(prices) == 1
    assert prices[0].room_type == "大床房"
    assert prices[0].price == 399


@pytest.mark.asyncio
async def test_execute_skips_when_dates_missing():
    hotels = [Hotel(id="h1", name="测试酒店")]
    skill = FetchPlatformPrices()

    result = await skill.execute(hotels=hotels, check_in="2026-06-01", check_out=None)

    assert result == hotels
    assert result[0].prices == []
