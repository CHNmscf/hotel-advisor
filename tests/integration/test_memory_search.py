"""集成测试 — 会话记忆 + 搜索路由 (Phase F)

验证 MemoryManager 与 search API 端到端的集成行为：
    1. 首次搜索创建 history
    2. 追问续接（第二次搜索携带 session_id）
    3. 过期降级（TTL 到期后降级为无记忆搜索）
    4. 跨 session 隔离
    5. 并发安全

注意：这些测试使用 mock 替代 LLM 调用，聚焦于记忆读写逻辑正确性。
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from src.core.memory import ConversationHistory, MemoryManager, Message
from src.core.session import InMemorySessionStore, get_store


# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _clean_store():
    """每个测试前清空全局 SessionStore（避免测试间干扰）"""
    store = get_store()
    if hasattr(store, "_data"):
        store._data.clear()
    yield
    if hasattr(store, "_data"):
        store._data.clear()


@pytest.fixture
def client():
    """FastAPI TestClient（同步）"""
    from src.api.app import app
    return TestClient(app)


@pytest.fixture
def mock_graph_result():
    """模拟 Agent 图执行结果（跳过 LLM 调用）"""
    from src.core.types import Hotel, HotelPrice, Platform, ParsedIntent, Recommendation, Score, SearchStatus

    intent = ParsedIntent(location="上海外滩", budget_max=500)
    hotel = Hotel(
        id="h_test_001",
        name="测试亚朵酒店",
        city="上海",
        prices=[HotelPrice(platform=Platform.CTRIP, room_type="大床房", price=380)],
    )
    rec = Recommendation(
        rank=1,
        hotel=hotel,
        score=Score(hotel_id="h_test_001", price_score=80, review_score=70, visual_score=75),
        reason="测试推荐",
    )
    return {
        "raw_text": "上海外滩附近500以内",
        "parsed_intent": intent,
        "needs_clarification": False,
        "candidates": [hotel],
        "recommendations": [rec],
        "status": SearchStatus.COMPLETED,
    }


# ── Test 1: 首次搜索创建 history ─────────────────────────────────────────────


class TestFirstSearchCreatesHistory:
    """首次搜索（带 session_id）应创建并保存 conversation_history"""

    def test_creates_history_on_first_search(self, client, mock_graph_result):
        session_id = "test_session_first_001"

        with patch("src.api.routes.search.get_graph") as mock_get_graph:
            mock_graph = AsyncMock()
            mock_graph.ainvoke = AsyncMock(return_value=mock_graph_result)
            mock_get_graph.return_value = mock_graph

            resp = client.post("/api/search", json={
                "query": "上海外滩附近500以内",
                "session_id": session_id,
            })

        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "completed"

        # 验证 history 已写入 store
        store = get_store()
        mm = MemoryManager(store)
        history = mm.load(session_id)

        assert history is not None
        assert history.session_id == session_id
        assert len(history.messages) == 2  # 1 user + 1 assistant
        assert history.messages[0].role == "user"
        assert "上海外滩" in history.messages[0].content
        assert history.messages[1].role == "assistant"
        assert history.latest_results == ["h_test_001"]


# ── Test 2: 追问续接 ─────────────────────────────────────────────────────────


class TestFollowUpContinuesHistory:
    """第二次搜索（同一 session_id）应续接已有 history"""

    def test_second_search_appends_to_history(self, client, mock_graph_result):
        session_id = "test_session_followup_001"
        store = get_store()
        mm = MemoryManager(store)

        # 预先写入一轮对话
        history = mm.get_or_create(session_id)
        mm.append_user_message(history, "上海外滩附近500以内")
        history.messages.append(Message(role="assistant", content="推荐了1家酒店: #1 测试亚朵酒店(¥380)"))
        history.latest_results = ["h_test_001"]
        mm.save(history)

        # 第二次搜索
        with patch("src.api.routes.search.get_graph") as mock_get_graph:
            mock_graph = AsyncMock()
            mock_graph.ainvoke = AsyncMock(return_value=mock_graph_result)
            mock_get_graph.return_value = mock_graph

            resp = client.post("/api/search", json={
                "query": "换便宜点的",
                "session_id": session_id,
            })

        assert resp.status_code == 200

        # 验证 history 已追加
        updated = mm.load(session_id)
        assert updated is not None
        assert len(updated.messages) == 4  # 原2条 + 新1 user + 新1 assistant
        assert updated.messages[2].role == "user"
        assert "换便宜点的" in updated.messages[2].content

    def test_history_injected_into_graph_state(self, client, mock_graph_result):
        """验证 graph 被调用时 state 包含 conversation_history"""
        session_id = "test_session_inject_001"
        store = get_store()
        mm = MemoryManager(store)

        # 预先写入对话
        history = mm.get_or_create(session_id)
        mm.append_user_message(history, "第一次查询")
        history.messages.append(Message(role="assistant", content="第一次回复"))
        mm.save(history)

        captured_state = {}

        async def capture_invoke(state):
            captured_state.update(state)
            return mock_graph_result

        with patch("src.api.routes.search.get_graph") as mock_get_graph:
            mock_graph = AsyncMock()
            mock_graph.ainvoke = AsyncMock(side_effect=capture_invoke)
            mock_get_graph.return_value = mock_graph

            client.post("/api/search", json={
                "query": "第二次查询",
                "session_id": session_id,
            })

        # 验证 conversation_history 注入到了 AgentState
        assert "conversation_history" in captured_state
        injected_history = captured_state["conversation_history"]
        assert injected_history is not None
        assert len(injected_history.messages) >= 2  # 至少有前一轮 + 当前 user


# ── Test 3: 过期降级 ─────────────────────────────────────────────────────────


class TestExpiredSessionDegrades:
    """session 过期后降级为无记忆搜索（不报错）"""

    def test_expired_history_degrades_gracefully(self, client, mock_graph_result):
        session_id = "test_session_expired_001"
        store = get_store()

        # 手动设置一个已过期的 history（TTL=0 使其立即过期）
        history = ConversationHistory(session_id=session_id)
        history.messages.append(Message(role="user", content="旧查询"))
        store.set(session_id, "conversation_history", history, ttl=0)

        # 等一秒确保过期
        import time
        time.sleep(0.1)

        with patch("src.api.routes.search.get_graph") as mock_get_graph:
            mock_graph = AsyncMock()
            mock_graph.ainvoke = AsyncMock(return_value=mock_graph_result)
            mock_get_graph.return_value = mock_graph

            resp = client.post("/api/search", json={
                "query": "新查询",
                "session_id": session_id,
            })

        # 应正常返回结果（降级为新 session）
        assert resp.status_code == 200
        assert resp.json()["status"] == "completed"


# ── Test 4: 跨 session 隔离 ──────────────────────────────────────────────────


class TestCrossSessionIsolation:
    """不同 session_id 的 history 互不干扰"""

    def test_different_sessions_isolated(self, client, mock_graph_result):
        store = get_store()
        mm = MemoryManager(store)

        sid_a = "test_session_A_001"
        sid_b = "test_session_B_001"

        # session A 写入数据
        history_a = mm.get_or_create(sid_a)
        mm.append_user_message(history_a, "A的查询")
        history_a.messages.append(Message(role="assistant", content="A的结果"))
        mm.save(history_a)

        # session B 搜索
        with patch("src.api.routes.search.get_graph") as mock_get_graph:
            mock_graph = AsyncMock()
            mock_graph.ainvoke = AsyncMock(return_value=mock_graph_result)
            mock_get_graph.return_value = mock_graph

            client.post("/api/search", json={
                "query": "B的查询",
                "session_id": sid_b,
            })

        # 验证 A 的 history 未被修改
        history_a_check = mm.load(sid_a)
        assert history_a_check is not None
        assert len(history_a_check.messages) == 2
        assert history_a_check.messages[0].content == "A的查询"

        # 验证 B 有自己的 history
        history_b_check = mm.load(sid_b)
        assert history_b_check is not None
        assert history_b_check.messages[0].content == "B的查询"


# ── Test 5: 并发安全 ─────────────────────────────────────────────────────────


class TestConcurrentSafety:
    """多个并发请求操作同一 session 不崩溃（InMemoryStore 线程安全）"""

    def test_concurrent_memory_operations(self):
        """直接测试 MemoryManager 并发读写"""
        store = InMemorySessionStore()
        mm = MemoryManager(store)
        session_id = "test_concurrent_001"

        errors: list[Exception] = []

        def worker(thread_id: int):
            try:
                for i in range(10):
                    history = mm.get_or_create(session_id)
                    mm.append_user_message(history, f"Thread-{thread_id} msg-{i}")
                    mm.truncate(history)
                    mm.save(history)
            except Exception as e:
                errors.append(e)

        import threading
        threads = [threading.Thread(target=worker, args=(tid,)) for tid in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # 无异常
        assert len(errors) == 0, f"Concurrent errors: {errors}"

        # history 应该存在且不为空
        final = mm.load(session_id)
        assert final is not None
        assert len(final.messages) > 0
