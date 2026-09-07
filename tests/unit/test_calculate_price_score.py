"""单元测试 — 性价比评分算法 (src/skills/calculate_price_score.py)"""

from __future__ import annotations

import pytest

from src.core.types import Hotel, HotelPrice, Platform
from src.skills.calculate_price_score import CalculatePriceScore


def _make_hotel(
    hid: str,
    prices: list[tuple[Platform, float]],
    breakfast: bool = False,
) -> Hotel:
    return Hotel(
        id=hid,
        name=f"Hotel {hid}",
        prices=[
            HotelPrice(
                platform=p,
                room_type="标准间",
                price=price,
                has_breakfast=breakfast,
            )
            for p, price in prices
        ],
    )


class TestCalculatePriceScore:

    @pytest.mark.asyncio
    async def test_cheaper_scores_higher(self):
        """便宜酒店分数更高"""
        hotels = [
            _make_hotel("cheap", [(Platform.MEITUAN, 200)]),
            _make_hotel("expensive", [(Platform.CTRIP, 800)]),
        ]
        skill = CalculatePriceScore()
        scores = await skill.execute(hotels=hotels)

        assert scores["cheap"] > scores["expensive"]

    @pytest.mark.asyncio
    async def test_within_budget_bonus(self):
        """预算内有加分"""
        hotels = [
            _make_hotel("in_budget", [(Platform.MEITUAN, 400)]),
            _make_hotel("over_budget", [(Platform.CTRIP, 600)]),
        ]
        skill = CalculatePriceScore()
        scores_with = await skill.execute(hotels=hotels, budget_max=500)
        scores_without = await skill.execute(hotels=hotels, budget_max=None)

        # in_budget 在有预算限制时应获得更高分
        assert scores_with["in_budget"] >= scores_without["in_budget"]

    @pytest.mark.asyncio
    async def test_multi_platform_bonus(self):
        """多平台覆盖有加分"""
        single = _make_hotel("single", [(Platform.CTRIP, 400)])
        multi = _make_hotel(
            "multi",
            [(Platform.CTRIP, 400), (Platform.MEITUAN, 400), (Platform.DOUYIN, 400)],
        )
        skill = CalculatePriceScore()
        scores = await skill.execute(hotels=[single, multi])

        assert scores["multi"] > scores["single"]

    @pytest.mark.asyncio
    async def test_no_prices_fallback(self):
        """无价格数据时给默认分"""
        hotels = [Hotel(id="empty", name="Empty Hotel")]
        skill = CalculatePriceScore()
        scores = await skill.execute(hotels=hotels)
        assert scores["empty"] == 50.0

    @pytest.mark.asyncio
    async def test_score_range(self):
        """分数在 0~100 范围内"""
        hotels = [
            _make_hotel("h1", [(Platform.MEITUAN, 100)]),
            _make_hotel("h2", [(Platform.CTRIP, 5000)]),
        ]
        skill = CalculatePriceScore()
        scores = await skill.execute(hotels=hotels)

        for s in scores.values():
            assert 0 <= s <= 100
