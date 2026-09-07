"""Golden Test Set — 核心场景回归验证

验证各场景下的权重是否符合预期设计，
以及评分算法的稳定性和正确性。
"""

from __future__ import annotations

import pytest

from src.core.scoring import compute_final_scores, get_weights, rank_recommendations
from src.core.types import (
    Hotel,
    HotelPrice,
    Platform,
    Recommendation,
    Score,
    ScoreWeights,
    TravelScenario,
)


class TestScenarioWeights:
    """验证场景权重符合设计预期"""

    def test_budget_prioritizes_price(self):
        """穷游场景: 性价比权重 ≥ 0.5"""
        w = get_weights(TravelScenario.BUDGET)
        assert w.price >= 0.5

    def test_couple_prioritizes_visual(self):
        """情侣场景: 颜值权重 ≥ 0.4"""
        w = get_weights(TravelScenario.COUPLE)
        assert w.visual >= 0.4

    def test_business_prioritizes_review(self):
        """商务场景: 口碑权重 ≥ 0.35"""
        w = get_weights(TravelScenario.BUSINESS)
        assert w.review >= 0.35

    def test_family_prioritizes_review(self):
        """亲子场景: 口碑权重 ≥ 0.35"""
        w = get_weights(TravelScenario.FAMILY)
        assert w.review >= 0.35

    def test_weights_sum_to_one(self):
        """所有场景权重之和 = 1.0"""
        for scenario in TravelScenario:
            w = get_weights(scenario)
            assert abs(w.price + w.review + w.visual - 1.0) < 0.01, f"Failed for {scenario}"


class TestGoldenRanking:
    """Golden ranking 用例: 确保特定场景下排序符合直觉"""

    @pytest.fixture
    def three_hotels(self):
        """构造三种典型酒店"""
        return [
            Score(hotel_id="cheap", price_score=95, review_score=50, visual_score=40),
            Score(hotel_id="reviewed", price_score=50, review_score=95, visual_score=50),
            Score(hotel_id="pretty", price_score=40, review_score=50, visual_score=95),
        ]

    def test_budget_cheap_wins(self, three_hotels):
        """穷游场景: 便宜酒店排第一"""
        ranked = compute_final_scores(three_hotels, TravelScenario.BUDGET)
        assert ranked[0].hotel_id == "cheap"

    def test_couple_pretty_wins(self, three_hotels):
        """情侣场景: 颜值酒店排第一"""
        ranked = compute_final_scores(three_hotels, TravelScenario.COUPLE)
        assert ranked[0].hotel_id == "pretty"

    def test_business_reviewed_wins(self, three_hotels):
        """商务场景: 口碑酒店排第一"""
        ranked = compute_final_scores(three_hotels, TravelScenario.BUSINESS)
        assert ranked[0].hotel_id == "reviewed"


class TestGoldenTopK:
    """Golden Top K 用例"""

    def test_top_k_limits_output(self):
        """Top K 限制输出数量"""
        recs = [
            Recommendation(
                rank=0,
                hotel=Hotel(id=f"h{i}", name=f"Hotel {i}"),
                score=Score(hotel_id=f"h{i}", price_score=80 - i, review_score=70, visual_score=60),
                reason="",
            )
            for i in range(20)
        ]
        ranked = rank_recommendations(recs, top_k=10)
        assert len(ranked) == 10
        assert ranked[0].rank == 1
        assert ranked[-1].rank == 10

    def test_top_k_preserves_order(self):
        """Top K 按分数降序"""
        recs = [
            Recommendation(
                rank=0,
                hotel=Hotel(id=f"h{i}", name=f"Hotel {i}"),
                score=Score(hotel_id=f"h{i}", price_score=float(i * 10), review_score=50, visual_score=50),
                reason="",
            )
            for i in range(5)
        ]
        ranked = rank_recommendations(recs, top_k=5)
        for i in range(len(ranked) - 1):
            assert ranked[i].score.final_score >= ranked[i + 1].score.final_score
