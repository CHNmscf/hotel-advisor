"""会话记忆管理器 — Phase F 新增模块

负责对话历史的读取、截断、追加、摘要生成，
为多轮对话提供上下文记忆支持。

职责边界：
    1. 从 SessionStore 读写 ConversationHistory
    2. 滑动窗口截断（保留最近 K 轮）
    3. 将 assistant 回复压缩为摘要后存入 history
    4. 构建带 history 上下文的 LLM prompt 片段

不负责：
    - session_id 的生成/校验（由 session.py 负责）
    - LangGraph 图结构（graph.py 不动）
    - LLM 调用（仅做纯文本拼接）

设计约束：
    - 本模块任何异常 **不得阻断** 主搜索流程
    - 复用 SessionStore 存储，Phase 1 零新依赖
    - assistant 消息只存摘要（≤100 tokens），防止 token 爆炸
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

from src.core.session import SessionStore
from src.core.types import ParsedIntent, Recommendation

logger = logging.getLogger(__name__)

# ── 配置常量 ──────────────────────────────────────────────────────────────────

MAX_TURNS: int = 3  # 滑动窗口：保留最近 3 轮（6 条消息）
HISTORY_STORE_KEY: str = "conversation_history"
SUMMARY_MAX_HOTELS: int = 5  # assistant 摘要中最多展示的酒店数


# ── 数据模型 ──────────────────────────────────────────────────────────────────


class Message(BaseModel):
    """单条对话消息"""

    role: Literal["user", "assistant"]
    content: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    metadata: dict = Field(default_factory=dict)


class ConversationHistory(BaseModel):
    """一个 session 的完整对话记忆体

    Attributes:
        session_id: 会话标识，与 SessionStore key 一致
        messages: 按时间排序的消息列表
        latest_intent: 最近一次解析出的结构化意图（用于指代消解）
        latest_results: 最近一次推荐的 hotel_id 列表（用于 "第二家" 等指代）
    """

    session_id: str
    messages: list[Message] = Field(default_factory=list)
    latest_intent: ParsedIntent | None = None
    latest_results: list[str] = Field(default_factory=list)
    latest_intent_v3: dict | None = None
    latest_decisions: list[dict[str, str]] = Field(default_factory=list)

    @property
    def turn_count(self) -> int:
        """当前对话轮数（一轮 = 1 user + 1 assistant）"""
        user_msgs = sum(1 for m in self.messages if m.role == "user")
        assistant_msgs = sum(1 for m in self.messages if m.role == "assistant")
        return min(user_msgs, assistant_msgs)


# ── 记忆管理器 ────────────────────────────────────────────────────────────────


class MemoryManager:
    """会话记忆的读写与截断管理

    典型用法::

        store = get_store()
        mm = MemoryManager(store)
        history = mm.get_or_create(session_id)
        mm.append_user_message(history, "上海外滩附近 500 以内")
        history = mm.truncate(history)
        # ... graph.ainvoke(state) ...
        mm.append_assistant_summary(history, recommendations, intent)
        mm.save(history)
    """

    def __init__(self, store: SessionStore, max_turns: int = MAX_TURNS) -> None:
        self._store = store
        self._max_turns = max_turns

    # ── 读写 ──

    def load(self, session_id: str) -> ConversationHistory | None:
        """从 SessionStore 加载 history；不存在或已过期返回 None"""
        raw = self._store.get(session_id, HISTORY_STORE_KEY)
        if raw is None:
            return None
        if isinstance(raw, ConversationHistory):
            return raw
        # 兼容 JSON 序列化后的 dict（为未来 Redis 做准备）
        try:
            return ConversationHistory.model_validate(raw)
        except Exception:
            logger.warning("History deserialization failed for session %s, discarding", session_id)
            return None

    def save(self, history: ConversationHistory) -> None:
        """将 history 写回 SessionStore（自动续期 TTL）"""
        self._store.set(history.session_id, HISTORY_STORE_KEY, history)
        logger.debug(
            "Saved history for session %s: %d messages",
            history.session_id[:8],
            len(history.messages),
        )

    def get_or_create(self, session_id: str) -> ConversationHistory:
        """加载已有 history，不存在则创建空白 history"""
        existing = self.load(session_id)
        if existing is not None:
            return existing
        logger.debug("Creating new history for session %s", session_id[:8])
        return ConversationHistory(session_id=session_id)

    # ── 追加消息 ──

    def append_user_message(self, history: ConversationHistory, content: str) -> None:
        """追加一条用户消息到 history"""
        history.messages.append(Message(role="user", content=content))

    def append_assistant_summary(
        self,
        history: ConversationHistory,
        recommendations: list[Recommendation],
        intent: ParsedIntent | None = None,
        intent_v3: dict | None = None,
    ) -> None:
        """将推荐结果压缩为摘要文本后追加到 history

        同时更新 latest_intent 和 latest_results，供后续指代消解使用。
        """
        summary = self._build_summary(recommendations)
        history.messages.append(
            Message(
                role="assistant",
                content=summary,
                metadata={"recommendation_count": len(recommendations)},
            )
        )
        # 更新指代消解所需的上下文
        if intent is not None:
            history.latest_intent = intent
        if intent_v3 is not None:
            history.latest_intent_v3 = intent_v3
        history.latest_results = [r.hotel.id for r in recommendations[:10]]
        history.latest_decisions = [
            {
                "decision_id": r.decision.decision_id if r.decision else "",
                "hotel_uid": r.hotel.id,
            }
            for r in recommendations[:10]
        ]

    def append_action_summary(self, history: ConversationHistory, content: str) -> None:
        """Append a non-search response without destroying the latest result mapping."""
        history.messages.append(
            Message(
                role="assistant",
                content=content[:500],
                metadata={"response_type": "intent_action"},
            )
        )

    # ── 截断 ──

    def truncate(self, history: ConversationHistory) -> ConversationHistory:
        """滑动窗口截断：只保留最近 max_turns 轮（每轮 = 1 user + 1 assistant）

        截断后 history 对象被原地修改并返回（方便链式调用）。
        """
        max_messages = self._max_turns * 2
        if len(history.messages) > max_messages:
            dropped = len(history.messages) - max_messages
            history.messages = history.messages[-max_messages:]
            logger.debug(
                "Truncated history for session %s: dropped %d messages, kept %d",
                history.session_id[:8],
                dropped,
                max_messages,
            )
        return history

    # ── Prompt 构建 ──

    @staticmethod
    def build_history_prompt(history: ConversationHistory) -> str:
        """将 history 格式化为可注入 LLM prompt 的文本片段

        格式示例::

            [对话历史]
            用户: 上海外滩附近500以内
            助手: 推荐了8家酒店: #1亚朵(¥380) #2全季(¥320) ...
            [上轮推荐编号映射] #1=hotel_001, #2=hotel_002, ...

        Returns:
            格式化后的文本；若 history 为空则返回空字符串
        """
        if not history.messages:
            return ""

        lines: list[str] = ["[对话历史]"]
        for msg in history.messages:
            prefix = "用户" if msg.role == "user" else "助手"
            lines.append(f"{prefix}: {msg.content}")

        # 附加上轮推荐的编号映射，帮助 LLM 做指代消解
        if history.latest_results:
            mapping = ", ".join(f"#{i + 1}={hid}" for i, hid in enumerate(history.latest_results))
            lines.append(f"[上轮推荐编号映射] {mapping}")

        return "\n".join(lines)

    # ── 内部方法 ──

    @staticmethod
    def _build_summary(recommendations: list[Recommendation]) -> str:
        """将推荐列表压缩为简短摘要文本（≤100 tokens）

        策略：只展示前 SUMMARY_MAX_HOTELS 家酒店的名称和最低价。
        """
        if not recommendations:
            return "未找到符合条件的酒店。"

        parts: list[str] = [f"推荐了{len(recommendations)}家酒店:"]
        for r in recommendations[:SUMMARY_MAX_HOTELS]:
            h = r.hotel
            price_str = ""
            if h.prices:
                min_price = min(p.price for p in h.prices)
                price_str = f"¥{min_price:.0f}"
            parts.append(f"#{r.rank} {h.name}({price_str})")

        return " ".join(parts)
