"""性价比评分算法 Skill — 纯规则计算，无 LLM 调用

根据酒店的多平台价格数据计算 price_score (0~100)：
- 有更多平台覆盖 → 加分
- 最低价越低（相对于预算）→ 分越高
- 有抖音团购等特价渠道 → 额外加分
"""

from __future__ import annotations

import logging
from typing import Any

from src.core.types import Hotel, Platform
from src.skills.base_skill import BaseSkill, register_skill

logger = logging.getLogger(__name__)


@register_skill("calculate_price_score")
class CalculatePriceScore(BaseSkill):
    """性价比评分 Skill"""

    @property
    def name(self) -> str:
        return "calculate_price_score"

    @property
    def description(self) -> str:
        return "根据多平台价格数据计算酒店的性价比评分"

    async def execute(
        self,
        *,
        hotels: list[Hotel],
        budget_max: float | None = None,
        **kwargs: Any,
    ) -> dict[str, float]:
        """计算所有候选酒店的 price_score

        Args:
            hotels: 候选酒店列表
            budget_max: 用户预算上限（可选）

        Returns:
            {hotel_id: price_score} 映射
        """
        if not hotels:
            return {}

        # 收集所有有效最低价
        min_prices: dict[str, float] = {}
        for hotel in hotels:
            if hotel.min_price is not None and hotel.min_price > 0:
                min_prices[hotel.id] = hotel.min_price

        if not min_prices:
            return {h.id: 50.0 for h in hotels}  # 无价格数据时给中间分

        # 价格范围
        all_prices = list(min_prices.values())
        price_floor = min(all_prices)
        price_ceil = max(all_prices)
        price_range = price_ceil - price_floor if price_ceil > price_floor else 1.0

        scores: dict[str, float] = {}
        for hotel in hotels:
            scores[hotel.id] = self._score_hotel(
                hotel, min_prices.get(hotel.id), price_floor, price_range, budget_max
            )

        return scores

    def _score_hotel(
        self,
        hotel: Hotel,
        min_price: float | None,
        price_floor: float,
        price_range: float,
        budget_max: float | None,
    ) -> float:
        """计算单家酒店的 price_score"""
        if min_price is None or min_price <= 0:
            return 30.0  # 无价格数据降级

        # 1. 相对价格分 (0~60)：越便宜分越高
        relative_score = (1 - (min_price - price_floor) / price_range) * 60

        # 2. 预算匹配分 (0~20)：在预算内加分
        budget_score = 0.0
        if budget_max:
            if min_price <= budget_max:
                budget_score = 20.0
            elif min_price <= budget_max * 1.2:
                budget_score = 10.0  # 略超预算

        # 3. 平台覆盖分 (0~10)：更多平台 → 竞争更充分
        platform_count = len(set(p.platform for p in hotel.prices))
        coverage_score = min(platform_count * 3.0, 10.0)

        # 4. 特价渠道加分 (0~10)：抖音团购等
        special_score = 0.0
        if any(p.platform == Platform.DOUYIN for p in hotel.prices):
            special_score += 5.0
        if hotel.prices and any(p.has_breakfast for p in hotel.prices):
            special_score += 5.0

        total = relative_score + budget_score + coverage_score + special_score
        return round(min(max(total, 0), 100), 2)
