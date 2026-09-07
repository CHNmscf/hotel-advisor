"""集成测试 — 酒店详情与横向对比 REST API"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from src.api.app import app
from src.api.routes.hotels import _hotel_cache, cache_hotel
from src.core.types import Hotel, HotelPrice, Platform


@pytest.fixture
def client():
    _hotel_cache.clear()
    return TestClient(app)


@pytest.fixture
def seeded_client(client):
    """预填充酒店缓存"""
    cache_hotel("h1", Hotel(
        id="h1", name="亚朵酒店(外滩店)", city="上海", star=4, rating=4.5,
        prices=[
            HotelPrice(platform=Platform.CTRIP, room_type="大床房", price=459),
            HotelPrice(platform=Platform.MEITUAN, room_type="大床房", price=439),
        ],
        tags=["近地铁"],
    ))
    cache_hotel("h2", Hotel(
        id="h2", name="全季酒店(外滩店)", city="上海", star=3, rating=4.2,
        prices=[
            HotelPrice(platform=Platform.MEITUAN, room_type="标准间", price=289),
        ],
        tags=["经济实惠"],
    ))
    return client


class TestHotelDetail:
    """酒店详情接口"""

    def test_get_cached_hotel(self, seeded_client):
        resp = seeded_client.get("/api/hotels/h1")
        assert resp.status_code == 200
        data = resp.json()
        assert data["hotel"]["name"] == "亚朵酒店(外滩店)"
        assert data["price_status"] == "feature_disabled"
        assert data["prices"] == []
        assert data["price_summary"]["platform_count"] == 0
        assert data["quality"]["hotel_quality_score"] is None

    def test_hotel_not_found(self, client):
        resp = client.get("/api/hotels/nonexistent")
        assert resp.status_code == 404

    def test_get_hotel_prices(self, seeded_client):
        resp = seeded_client.get("/api/hotels/h1/prices")
        assert resp.status_code == 200
        data = resp.json()
        assert data["hotel_name"] == "亚朵酒店(外滩店)"
        assert data["price_status"] == "feature_disabled"
        assert data["prices"] == []


class TestCompareHotels:
    """横向对比接口"""

    def test_compare_by_direct_input(self, client):
        resp = client.post("/api/hotels/compare", json={
            "hotels": [
                {"name": "酒店A", "star": 4, "rating": 4.5,
                 "prices": [{"platform": "ctrip", "room_type": "大床房", "price": 500}]},
                {"name": "酒店B", "star": 3, "rating": 4.0,
                 "prices": [{"platform": "meituan", "room_type": "标准间", "price": 300}]},
            ],
            "scenario": "leisure",
        })
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["comparison"]) == 2
        assert data["highlights"]["best_overall"]

    def test_compare_insufficient_hotels(self, client):
        resp = client.post("/api/hotels/compare", json={
            "hotels": [{"name": "只有一家"}],
        })
        assert resp.status_code == 400

    def test_compare_with_budget(self, client):
        resp = client.post("/api/hotels/compare", json={
            "hotels": [
                {"name": "贵酒店", "prices": [{"platform": "ctrip", "price": 1000}]},
                {"name": "便宜酒店", "prices": [{"platform": "meituan", "price": 200}]},
            ],
            "scenario": "budget",
            "budget_max": 300,
        })
        assert resp.status_code == 200
        data = resp.json()
        assert data["highlights"]["best_price"] == "便宜酒店"
