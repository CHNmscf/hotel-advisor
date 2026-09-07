"""单元测试 — 核心数据类型 (src/core/types.py)"""

from __future__ import annotations

import pytest

from src.core.types import (
    Hotel,
    HotelPrice,
    ParsedIntent,
    Platform,
    Score,
    ScoreWeights,
    TravelScenario,
)


class TestHotel:
    """Hotel 实体测试"""

    def test_min_price(self, sample_hotel: Hotel):
        assert sample_hotel.min_price == 399.0

    def test_best_platform(self, sample_hotel: Hotel):
        assert sample_hotel.best_platform == Platform.DOUYIN

    def test_min_price_empty(self):
        hotel = Hotel(id="empty", name="空酒店")
        assert hotel.min_price is None
        assert hotel.best_platform is None

    def test_star_validation(self):
        with pytest.raises(ValueError):
            Hotel(id="bad", name="test", star=6)

    def test_rating_validation(self):
        with pytest.raises(ValueError):
            Hotel(id="bad", name="test", rating=6.0)


class TestScore:
    """评分计算测试"""

    def test_default_weights(self):
        score = Score(
            hotel_id="h1",
            price_score=80.0,
            review_score=70.0,
            visual_score=90.0,
        )
        result = score.compute_final()
        # 0.4*80 + 0.3*70 + 0.3*90 = 32 + 21 + 27 = 80.0
        assert result == 80.0
        assert score.final_score == 80.0

    def test_custom_weights(self):
        score = Score(
            hotel_id="h1",
            price_score=100.0,
            review_score=50.0,
            visual_score=50.0,
        )
        weights = ScoreWeights(price=0.6, review=0.2, visual=0.2)
        result = score.compute_final(weights)
        # 0.6*100 + 0.2*50 + 0.2*50 = 60 + 10 + 10 = 80.0
        assert result == 80.0

    def test_score_range_validation(self):
        with pytest.raises(ValueError):
            Score(hotel_id="h1", price_score=101.0)

    def test_all_zero(self):
        score = Score(hotel_id="h1")
        assert score.compute_final() == 0.0


class TestParsedIntent:
    """意图解析结果测试"""

    def test_is_complete_with_full_recommendation_fields(self, sample_intent: ParsedIntent):
        assert sample_intent.is_complete is True

    def test_is_incomplete_without_location(self, sample_intent_incomplete: ParsedIntent):
        assert sample_intent_incomplete.is_complete is False

    def test_scenario_enum(self):
        intent = ParsedIntent(location="北京", scenario=TravelScenario.BUSINESS)
        assert intent.scenario == TravelScenario.BUSINESS

    def test_default_scenario(self):
        intent = ParsedIntent(location="北京")
        assert intent.scenario == TravelScenario.UNKNOWN

    def test_candidates_prices_and_full_recommendation_completeness(self):
        intent = ParsedIntent(location="北京", check_in="2026-06-01", nights=2)
        assert intent.can_search_candidates is True
        assert intent.can_run_full_recommendation is True
        assert intent.check_out == "2026-06-03"
        assert intent.can_fetch_prices is False
        assert intent.can_prepare_dated_outbound_link is True

    def test_defaults_only_after_core_complete(self):
        incomplete = ParsedIntent(location="北京")
        assert incomplete.with_core_defaults().guests == 2

        complete = ParsedIntent(location="北京", check_in="2026-06-01", nights=1)
        filled = complete.with_core_defaults()
        assert filled.guests == 2
        assert filled.room_count == 1
