"""集成测试 — FastAPI REST API

使用 TestClient + Mock Agent 层验证 HTTP 接口。
"""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from src.api.app import app
from src.core.types import Hotel, HotelPrice, Platform, SearchStatus


@pytest.fixture
def client():
    return TestClient(app)


class TestSearchAPI:
    """搜索接口集成测试"""

    def test_health_check(self, client):
        resp = client.get("/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"

    @patch("src.api.routes.search.get_graph")
    def test_search_complete(self, mock_get_graph, client):
        """测试正常搜索返回候选"""
        mock_graph = AsyncMock()
        mock_graph.ainvoke.return_value = {
            "needs_clarification": False,
            "status": SearchStatus.COMPLETED,
            "candidates": [
                Hotel(
                    id="h1",
                    name="测试酒店",
                    city="上海",
                    prices=[HotelPrice(platform=Platform.CTRIP, room_type="大床房", price=400)],
                ),
            ],
            "recommendations": [],
        }
        mock_get_graph.return_value = mock_graph

        resp = client.post("/api/search", json={"query": "上海外滩500以内"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "completed"
        assert data["recommendations"] == []
        assert "找到 1 家候选酒店" in data["message"]

    @patch("src.api.routes.search.get_graph")
    def test_search_clarification(self, mock_get_graph, client):
        """测试模糊输入触发追问"""
        from src.core.types import ClarifyQuestion

        mock_graph = AsyncMock()
        mock_graph.ainvoke.return_value = {
            "needs_clarification": True,
            "status": SearchStatus.CLARIFYING,
            "clarify_question": ClarifyQuestion(
                question="请问您想在哪个城市找酒店？",
                missing_fields=["location"],
            ),
            "candidates": [],
        }
        mock_get_graph.return_value = mock_graph

        resp = client.post("/api/search", json={"query": "帮我找个好酒店"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "clarifying"
        assert "城市" in data["message"]

    @patch("src.api.routes.search.get_graph")
    def test_search_error_handling(self, mock_get_graph, client):
        """测试 Agent 执行异常时返回 failed"""
        mock_graph = AsyncMock()
        mock_graph.ainvoke.side_effect = RuntimeError("LLM API timeout")
        mock_get_graph.return_value = mock_graph

        resp = client.post("/api/search", json={"query": "上海酒店"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "failed"
        assert "出错" in data["message"]

    def test_recommendations_not_found(self, client):
        """测试查询不存在的推荐"""
        resp = client.get("/api/recommendations/nonexistent")
        assert resp.status_code == 404


class TestClarifyAPI:
    """追问接口集成测试"""

    @patch("src.api.routes.search.get_graph")
    def test_clarify_flow(self, mock_get_graph, client):
        """测试完整追问流程：搜索(追问) → 追问(完成)"""
        from src.core.types import ClarifyQuestion

        mock_graph = AsyncMock()

        # 第一次调用：返回追问
        mock_graph.ainvoke.return_value = {
            "needs_clarification": True,
            "raw_text": "帮我找个好酒店",
            "status": SearchStatus.CLARIFYING,
            "clarify_question": ClarifyQuestion(
                question="请问想去哪个城市？",
                missing_fields=["location"],
            ),
            "candidates": [],
        }
        mock_get_graph.return_value = mock_graph

        resp1 = client.post("/api/search", json={"query": "帮我找个好酒店"})
        query_id = resp1.json()["query_id"]
        session_id = resp1.headers["X-Session-Id"]

        # 第二次调用：追问后返回结果
        mock_graph.ainvoke.return_value = {
            "needs_clarification": False,
            "status": SearchStatus.COMPLETED,
            "candidates": [
                Hotel(id="h1", name="上海测试酒店", city="上海"),
            ],
            "recommendations": [],
        }

        resp2 = client.post(
            "/api/search/clarify",
            headers={"X-Session-Id": session_id},
            json={"query_id": query_id, "answer": "上海"},
        )
        assert resp2.status_code == 200
        data = resp2.json()
        assert data["status"] == "completed"
        assert data["recommendations"] == []
        assert "找到 1 家候选酒店" in data["message"]

    def test_clarify_unknown_query(self, client):
        """测试追问不存在的 query_id"""
        resp = client.post(
            "/api/search/clarify",
            json={"query_id": "nonexistent", "answer": "上海"},
        )
        assert resp.status_code == 404
