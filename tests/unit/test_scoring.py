"""单元测试 — 综合评分算法 (src/core/scoring.py)"""

from __future__ import annotations

from src.core.scoring import compute_final_scores, get_weights, rank_recommendations
from src.core.types import (
    Hotel,
    Recommendation,
    Score,
    ScoreWeights,
    TravelScenario,
)


class TestGetWeights:
    """权重获取测试"""

    def test_default_weights(self):
        w = get_weights(TravelScenario.UNKNOWN)
        assert w.price == 0.4
        assert w.review == 0.3
        assert w.visual == 0.3

    def test_couple_scenario(self):
        w = get_weights(TravelScenario.COUPLE)
        assert w.visual == 0.5  # 情侣场景视觉权重最高

    def test_budget_scenario(self):
        w = get_weights(TravelScenario.BUDGET)
        assert w.price == 0.6  # 穷游场景价格权重最高


class TestComputeFinalScores:
    """批量评分测试"""

    def test_sorted_descending(self):
        scores = [
            Score(hotel_id="a", price_score=50, review_score=50, visual_score=50),
            Score(hotel_id="b", price_score=90, review_score=90, visual_score=90),
            Score(hotel_id="c", price_score=70, review_score=70, visual_score=70),
        ]
        result = compute_final_scores(scores)
        assert result[0].hotel_id == "b"
        assert result[1].hotel_id == "c"
        assert result[2].hotel_id == "a"

    def test_scenario_affects_order(self):
        scores = [
            Score(hotel_id="cheap", price_score=100, review_score=30, visual_score=30),
            Score(hotel_id="pretty", price_score=30, review_score=30, visual_score=100),
        ]
        # 穷游场景下 cheap 应排第一
        budget_result = compute_final_scores(scores, TravelScenario.BUDGET)
        assert budget_result[0].hotel_id == "cheap"

        # 情侣场景下 pretty 应排第一
        couple_result = compute_final_scores(scores, TravelScenario.COUPLE)
        assert couple_result[0].hotel_id == "pretty"


class TestRankRecommendations:
    """推荐排序测试"""

    def _make_rec(self, hotel_id: str, price: float, review: float, visual: float) -> Recommendation:
        return Recommendation(
            rank=0,
            hotel=Hotel(id=hotel_id, name=f"Hotel {hotel_id}"),
            score=Score(
                hotel_id=hotel_id,
                price_score=price,
                review_score=review,
                visual_score=visual,
            ),
        )

    def test_top_k(self):
        recs = [self._make_rec(f"h{i}", 50, 50, 50) for i in range(20)]
        result = rank_recommendations(recs, top_k=5)
        assert len(result) == 5

    def test_ranks_assigned(self):
        recs = [
            self._make_rec("a", 90, 90, 90),
            self._make_rec("b", 50, 50, 50),
            self._make_rec("c", 70, 70, 70),
        ]
        result = rank_recommendations(recs, top_k=3)
        assert result[0].rank == 1
        assert result[0].hotel.id == "a"
        assert result[2].rank == 3
        assert result[2].hotel.id == "b"
