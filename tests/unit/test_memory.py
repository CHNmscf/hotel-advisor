"""单元测试 — 会话记忆管理器 (src/core/memory.py)

Phase F 新增。覆盖 MemoryManager 的全部公开方法：
    - 创建 / 加载 / 保存
    - 追加用户消息 / 助手摘要
    - 滑动窗口截断
    - history prompt 构建
    - 推荐摘要生成
    - SessionStore 往返序列化
"""

from __future__ import annotations

import pytest

from src.core.memory import (
    HISTORY_STORE_KEY,
    ConversationHistory,
    MemoryManager,
    Message,
)
from src.core.session import InMemorySessionStore
from src.core.types import (
    Hotel,
    HotelPrice,
    ParsedIntent,
    Platform,
    Recommendation,
    Score,
    TravelScenario,
)


# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture
def store() -> InMemorySessionStore:
    """每个测试用例独立的 SessionStore 实例"""
    return InMemorySessionStore()


@pytest.fixture
def mm(store: InMemorySessionStore) -> MemoryManager:
    """绑定 store 的 MemoryManager"""
    return MemoryManager(store, max_turns=3)


@pytest.fixture
def sample_recommendations() -> list[Recommendation]:
    """用于测试的推荐结果列表"""
    hotels = [
        Hotel(
            id=f"h{i}",
            name=name,
            city="上海",
            prices=[HotelPrice(platform=Platform.CTRIP, room_type="大床房", price=price)],
        )
        for i, (name, price) in enumerate(
            [("亚朵酒店", 380), ("全季酒店", 320), ("桔子水晶", 350)],
            start=1,
        )
    ]
    return [
        Recommendation(
            rank=i + 1,
            hotel=h,
            score=Score(hotel_id=h.id, price_score=80, review_score=70, visual_score=75),
            reason=f"推荐理由 #{i + 1}",
        )
        for i, h in enumerate(hotels)
    ]


# ── Test: 创建空 history ─────────────────────────────────────────────────────


class TestCreateEmptyHistory:
    """get_or_create 在无已有 history 时返回空白对象"""

    def test_creates_with_correct_session_id(self, mm: MemoryManager):
        history = mm.get_or_create("sid_abc")
        assert history.session_id == "sid_abc"

    def test_creates_with_empty_messages(self, mm: MemoryManager):
        history = mm.get_or_create("sid_abc")
        assert history.messages == []
        assert history.latest_intent is None
        assert history.latest_results == []
        assert history.turn_count == 0


# ── Test: 追加用户消息 ───────────────────────────────────────────────────────


class TestAppendUserMessage:
    """append_user_message 正确追加消息"""

    def test_single_message(self, mm: MemoryManager):
        history = ConversationHistory(session_id="sid_1")
        mm.append_user_message(history, "上海外滩附近 500 以内")

        assert len(history.messages) == 1
        msg = history.messages[0]
        assert msg.role == "user"
        assert msg.content == "上海外滩附近 500 以内"
        assert msg.timestamp is not None

    def test_multiple_messages(self, mm: MemoryManager):
        history = ConversationHistory(session_id="sid_1")
        mm.append_user_message(history, "第一条")
        mm.append_user_message(history, "第二条")

        assert len(history.messages) == 2
        assert history.messages[0].content == "第一条"
        assert history.messages[1].content == "第二条"


# ── Test: 追加 assistant 摘要 ────────────────────────────────────────────────


class TestAppendAssistantSummary:
    """append_assistant_summary 正确生成摘要并更新指代上下文"""

    def test_appends_summary_message(
        self, mm: MemoryManager, sample_recommendations: list[Recommendation]
    ):
        history = ConversationHistory(session_id="sid_1")
        mm.append_assistant_summary(history, sample_recommendations)

        assert len(history.messages) == 1
        msg = history.messages[0]
        assert msg.role == "assistant"
        assert "推荐了3家酒店" in msg.content
        assert "亚朵酒店" in msg.content

    def test_updates_latest_results(
        self, mm: MemoryManager, sample_recommendations: list[Recommendation]
    ):
        history = ConversationHistory(session_id="sid_1")
        mm.append_assistant_summary(history, sample_recommendations)

        assert history.latest_results == ["h1", "h2", "h3"]

    def test_updates_latest_intent(
        self, mm: MemoryManager, sample_recommendations: list[Recommendation]
    ):
        history = ConversationHistory(session_id="sid_1")
        intent = ParsedIntent(location="上海外滩", scenario=TravelScenario.LEISURE)
        mm.append_assistant_summary(history, sample_recommendations, intent=intent)

        assert history.latest_intent is not None
        assert history.latest_intent.location == "上海外滩"

    def test_empty_recommendations(self, mm: MemoryManager):
        history = ConversationHistory(session_id="sid_1")
        mm.append_assistant_summary(history, [])

        assert len(history.messages) == 1
        assert "未找到" in history.messages[0].content
        assert history.latest_results == []

    def test_metadata_contains_count(
        self, mm: MemoryManager, sample_recommendations: list[Recommendation]
    ):
        history = ConversationHistory(session_id="sid_1")
        mm.append_assistant_summary(history, sample_recommendations)

        assert history.messages[0].metadata["recommendation_count"] == 3


# ── Test: 滑动窗口截断 ───────────────────────────────────────────────────────


class TestTruncate:
    """truncate 正确执行滑动窗口裁剪"""

    def test_within_limit_no_truncation(self, mm: MemoryManager):
        """消息数 ≤ max_turns*2 时不截断"""
        history = ConversationHistory(session_id="sid_1")
        # 3 轮 = 6 条消息，刚好等于窗口大小
        for i in range(3):
            history.messages.append(Message(role="user", content=f"Q{i}"))
            history.messages.append(Message(role="assistant", content=f"A{i}"))

        mm.truncate(history)
        assert len(history.messages) == 6

    def test_exceeds_limit_truncated(self, mm: MemoryManager):
        """消息数 > max_turns*2 时截断到最近 N 条"""
        history = ConversationHistory(session_id="sid_1")
        # 5 轮 = 10 条消息，超出窗口 (max_turns=3 → 6 条)
        for i in range(5):
            history.messages.append(Message(role="user", content=f"Q{i}"))
            history.messages.append(Message(role="assistant", content=f"A{i}"))

        mm.truncate(history)
        assert len(history.messages) == 6
        # 保留最后 3 轮（Q2/A2, Q3/A3, Q4/A4）
        assert history.messages[0].content == "Q2"
        assert history.messages[-1].content == "A4"

    def test_returns_same_object(self, mm: MemoryManager):
        """truncate 返回同一个 history 对象（支持链式调用）"""
        history = ConversationHistory(session_id="sid_1")
        result = mm.truncate(history)
        assert result is history


# ── Test: history prompt 构建 ────────────────────────────────────────────────


class TestBuildHistoryPrompt:
    """build_history_prompt 生成正确的 LLM 可注入文本（staticmethod）"""

    def test_empty_history_returns_empty(self):
        history = ConversationHistory(session_id="sid_1")
        assert MemoryManager.build_history_prompt(history) == ""

    def test_formats_messages(self):
        history = ConversationHistory(session_id="sid_1")
        history.messages = [
            Message(role="user", content="上海外滩"),
            Message(role="assistant", content="推荐了3家"),
        ]
        prompt = MemoryManager.build_history_prompt(history)

        assert "[对话历史]" in prompt
        assert "用户: 上海外滩" in prompt
        assert "助手: 推荐了3家" in prompt

    def test_includes_result_mapping(self):
        history = ConversationHistory(session_id="sid_1")
        history.messages = [Message(role="user", content="test")]
        history.latest_results = ["h001", "h002"]

        prompt = MemoryManager.build_history_prompt(history)
        assert "[上轮推荐编号映射]" in prompt
        assert "#1=h001" in prompt
        assert "#2=h002" in prompt

    def test_no_mapping_when_no_results(self):
        history = ConversationHistory(session_id="sid_1")
        history.messages = [Message(role="user", content="test")]
        history.latest_results = []

        prompt = MemoryManager.build_history_prompt(history)
        assert "[上轮推荐编号映射]" not in prompt


# ── Test: 摘要生成 ───────────────────────────────────────────────────────────


class TestBuildSummary:
    """_build_summary 静态方法正确生成摘要"""

    def test_empty_list(self):
        assert "未找到" in MemoryManager._build_summary([])

    def test_with_recommendations(self, sample_recommendations: list[Recommendation]):
        summary = MemoryManager._build_summary(sample_recommendations)
        assert "推荐了3家酒店" in summary
        assert "亚朵酒店" in summary
        assert "¥380" in summary

    def test_max_hotels_in_summary(self):
        """摘要中最多展示 SUMMARY_MAX_HOTELS 家"""
        hotels = [
            Hotel(
                id=f"h{i}",
                name=f"酒店{i}",
                prices=[HotelPrice(platform=Platform.CTRIP, room_type="大床房", price=100 * i)],
            )
            for i in range(1, 9)
        ]
        recs = [
            Recommendation(
                rank=i + 1,
                hotel=h,
                score=Score(hotel_id=h.id),
                reason="",
            )
            for i, h in enumerate(hotels)
        ]
        summary = MemoryManager._build_summary(recs)
        assert "推荐了8家酒店" in summary
        # 前 5 家出现在摘要中，第 6~8 家不出现
        assert "酒店5" in summary
        assert "酒店6" not in summary


# ── Test: 序列化往返 (load → save → load roundtrip) ──────────────────────────


class TestLoadSaveRoundtrip:
    """SessionStore 存取 ConversationHistory 的完整往返"""

    def test_save_then_load(self, mm: MemoryManager):
        history = ConversationHistory(session_id="sid_rt")
        history.messages.append(Message(role="user", content="hello"))
        history.messages.append(Message(role="assistant", content="hi"))
        history.latest_results = ["h1", "h2"]

        mm.save(history)
        loaded = mm.load("sid_rt")

        assert loaded is not None
        assert loaded.session_id == "sid_rt"
        assert len(loaded.messages) == 2
        assert loaded.messages[0].content == "hello"
        assert loaded.latest_results == ["h1", "h2"]

    def test_load_nonexistent_returns_none(self, mm: MemoryManager):
        assert mm.load("nonexistent_sid") is None

    def test_get_or_create_returns_existing(self, mm: MemoryManager):
        """get_or_create 优先返回已有 history"""
        history = ConversationHistory(session_id="sid_existing")
        history.messages.append(Message(role="user", content="saved"))
        mm.save(history)

        loaded = mm.get_or_create("sid_existing")
        assert len(loaded.messages) == 1
        assert loaded.messages[0].content == "saved"
