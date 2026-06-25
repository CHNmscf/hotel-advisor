# Feature Spec: Conversation Memory (会话记忆)

> Version: 0.1 | Status: Draft | Owner: @你

---

## 1. Why（背景 / 问题陈述）

当前系统每次搜索是无状态的。用户说"第二家呢"/"换便宜点的""以及在切换到其他的接口时候"时，
系统丢失上下文，必须重新输入完整条件。
本功能让系统记住对话历史，支持自然追问。

- 当前问题：`clarify_search` 追问靠字符串拼接 `f"{原文}。补充信息：{回答}"`，LLM 看不到对话结构
- 当前问题：`AgentState` 没有 `history` / `messages` 字段，多轮对话无处存
- 当前问题：`parse_intent_node` 只拿 `raw_text`，不看历史，"第二家呢"这种指代无法解析
- 期望效果：Agent 能记住前 N 轮对话，追问无需重复报信息

**要点**：列 2-3 个具体的"用户说了但系统不理解"的真实场景。这既是需求来源，也是最后的测试用例。

---

## 2. 用户场景（User Stories）

| # | 用户说 | 期望系统行为 |
|---|--------|------------|
| 1 | "上海陆家嘴 4月20-22日 2人 4000以下" | 正常搜索（第1轮） |
| 2 | "第二家离地铁远吗" | 识别"第二家"=上轮结果 rank=2，查位置 |
| 3 | "有没有更便宜的" | 保留其他条件，只改 budget 重搜 |
| 4 | "改成周末入住" | 保留城市/人数/预算，只改日期 |
| 5 | "帮我对比第一家和第三家" | 从记忆中取两家，调用对比功能 |

**要点**：这些场景直接就是验收用例。先写场景，后面的技术方案都是"怎么让这 5 个场景跑通"。

---

## 3. 影响范围分析（Impact Analysis）

| 文件 | 现状 | 要改什么 |
|------|------|---------|
| `agents/state.py` | 无 history 字段 | 新增 `conversation_history: Optional[ConversationHistory]` |
| `agents/coordinator.py` | `parse_intent_node` 只看 `raw_text` | 改为同时看 history，让 LLM 能解析指代 |
| `api/routes/search.py` | `_query_cache` 只存最新一轮 | 改为按 session_id 存对话链到 SessionStore |
| `core/session.py` | SessionStore 已有 get/set/TTL | 复用，存 history（零改动或极小改动） |
| `api/schemas/search_schema.py` | SearchRequest 无 session 概念 | 加 session_id 字段 |
| `agents/graph.py` | 图结构 | 不改（最小改动原则） |

**要点**：这告诉 AI"只动这几个文件，其他不要碰"。没有这一节，AI 会乱改一通。

---

## 4. 数据模型（Schema）

### 4.1 新增：Message

```python
class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    timestamp: datetime
    metadata: dict = {}   # 可存 query_id、recommendations 摘要等
```

### 4.2 新增：ConversationHistory

```python
class ConversationHistory(BaseModel):
    session_id: str
    messages: list[Message]           # 按时间顺序
    latest_intent: Optional[ParsedIntent]  # 最后一次解析的意图（追问时复用）
    latest_results: list[str]         # 最后一次推荐的 hotel_id 列表（解析"第二家"用）
```

### 4.3 修改：AgentState 新增字段

```python
# 在 AgentState(TypedDict) 中新增：
conversation_history: Optional[ConversationHistory]
```

**要点**：把字段名、类型、用途写清楚。AI 看到这个就能直接写代码，不用猜。

---

## 5. 核心流程（Flow）

### 5.1 首次搜索（第1轮）

```
用户 → SearchRequest(query, session_id=null)
     → 后端生成 session_id
     → parse_intent(raw_text)                    ← 无 history，正常解析
     → search → 三路评分 → 推荐
     → 存 history: [
         Message(role=user, content=query),
         Message(role=assistant, content=结果摘要)  ← 只存摘要，不存完整推荐
       ]
     → 返回结果 + session_id
```

### 5.2 追问（第2+轮）

```
用户 → SearchRequest(query="第二家离地铁远吗", session_id=xxx)
     → 从 SessionStore 读 history                ← 关键新增步骤
     → parse_intent(raw_text, history=history)    ← 关键改动！
        LLM 看到 history 就能理解"第二家"指谁
     → 后续流程同上
     → 追加本轮 user + assistant 到 history
     → 写回 SessionStore
```

**要点**：用箭头画出数据流向，重点标注"哪一步是新增/修改的"。

---

## 6. 技术决策（ADR）

### 决策 1：记忆存储位置

| 方案 | 优点 | 缺点 | 选择 |
|------|------|------|------|
| 复用现有 SessionStore（内存） | 零新依赖，已有 TTL | 重启丢失，单 worker | ✅ Phase 1 |
| Redis | 持久化，多 worker | 新增依赖 | Phase 2 |

**选择理由**：开发演示阶段内存够用，`SessionStore` 已经有 TTL 和线程安全。

### 决策 2：滑动窗口策略

| 方案 | 优点 | 缺点 | 选择 |
|------|------|------|------|
| 按轮数（最近 K=3 轮，6 条消息） | 简单可预测 | 长消息可能超 token | ✅ Phase 1 |
| 按 Token 数（≤2000 tokens） | 精确控制 | 需 tokenizer | Phase 2 兜底 |
| LLM Summary 压缩 | 最省 token | 额外调用、延迟 | Phase 2 |

**选择理由**：酒店场景通常 3-8 轮对话，K=3 的窗口覆盖绝大多数追问场景。

### 决策 3："第二家"指代消解

| 方案 | 优点 | 缺点 | 选择 |
|------|------|------|------|
| 在 history 的 assistant 消息里带编号映射 | 简单直接 | 占少量 token | ✅ |
| 正则/规则匹配 | 快 | 脆弱，覆盖不全 | ❌ |

**选择理由**：让 LLM 自己从 history 中理解指代，比写正则鲁棒得多。

### 决策 4：Assistant 消息存储策略

| 方案 | 优点 | 缺点 | 选择 |
|------|------|------|------|
| 只存摘要（~100 tokens） | 省 token，防爆炸 | 丢细节 | ✅ |
| 存完整回复（~800 tokens） | 信息全 | token 爆炸 | ❌ |

**选择理由**：酒店推荐回复很长（10 家×名称+价格），全存会导致 3 轮后 history 占 2400+ tokens。

---

## 7. 验收标准（Acceptance Criteria）

### 功能测试

- [ ] 场景 1：首次搜索 → 返回结果 + session_id → history 写入 SessionStore
- [ ] 场景 2：带 session_id 追问"第二家怎么样" → 正确识别指代，返回对应酒店信息
- [ ] 场景 3：追问"换便宜的" → 保留城市/日期，只改预算重搜
- [ ] 场景 4：新 session_id → 不受旧 session 影响（隔离性）
- [ ] 场景 5：超过 TTL（30 分钟） → history 自动清除，降级为首次搜索
- [ ] 场景 6：切换到其他的接口时候再切回原来的session → 原来的history保留，不会丢失

### 边界测试

- [ ] session_id 不存在 / 过期 → 降级为首次搜索（不报错）
- [ ] 对话超 10 轮 → 只保留最近 6 条消息（不爆 token）
- [ ] 并发同 session 请求 → 不丢消息（线程安全，已有 RLock）

### 非功能

- [ ] 单轮延迟增加 < 200ms
- [ ] 不引入新的 pip 依赖
- [ ] 不修改 `graph.py` 图结构

---

## 8. Out of Scope（不做的事）

- ❌ 不做持久化存储（Redis / DB）—— Phase 2
- ❌ 不做 Summary 压缩 —— Phase 2
- ❌ 不做 Token 精确计数截断 —— Phase 2 兜底
- ❌ 不做跨会话长期记忆（"记住用户上周偏好"）—— Phase 3 Vector Memory
- ❌ 不做对话导出 / 分享
- ❌ 不改 LangGraph 图结构（`graph.py` 不动）
- ❌ 不加"新对话"按钮（前端改动）—— 依赖 session TTL 自然过期

---
---

# Part II：功能实现方案

## 9. 核心逻辑流程图

### 9.1 会话记忆整体流程（Mermaid Flowchart）

```mermaid
flowchart TD
    A["用户输入<br/>POST /search"] --> B{"请求携带<br/>session_id ?"}
    B -->|"否（首次）"| C["生成新 session_id<br/>get_or_create_session_id()"]
    B -->|"是（追问）"| D["从 SessionStore 读取<br/>store.get(sid, 'history')"]
    C --> E["创建空 ConversationHistory"]
    D --> F{"history 存在<br/>且未过期?"}
    F -->|否| E
    F -->|是| G["滑动窗口截取<br/>最近 K=3 轮（6条消息）"]
    E --> H["注入 AgentState<br/>conversation_history 字段"]
    G --> H
    H --> I["parse_intent_node<br/>意图解析（带 history 上下文）"]
    I --> J{"needs_clarification?"}
    J -->|是| K["返回追问<br/>+ 追加 user msg 到 history"]
    J -->|否| L["search_candidates_node<br/>→ 三路并行评分 → aggregate"]
    L --> M["MemoryManager.summarize()<br/>生成 assistant 摘要（≤100 tokens）"]
    M --> N["追加 user + assistant<br/>到 history.messages"]
    N --> O["写回 SessionStore<br/>store.set(sid, 'history', history)"]
    O --> P["返回 SearchResponse<br/>+ session_id via Header"]
    K --> O

    style C fill:#e1f5fe
    style G fill:#fff3e0
    style I fill:#f3e5f5
    style M fill:#e8f5e9
```

### 9.2 多轮交互时序图（Mermaid Sequence）

```mermaid
sequenceDiagram
    participant U as 用户（前端）
    participant API as FastAPI<br/>routes/search.py
    participant SS as SessionStore<br/>core/session.py
    participant MM as MemoryManager<br/>core/memory.py
    participant G as LangGraph<br/>agents/graph.py
    participant LLM as Qwen3-Max<br/>意图解析

    Note over U,LLM: ═══ 第 1 轮：首次搜索 ═══
    U->>API: POST /search {query: "上海陆家嘴 4月20-22日 2人 4000以下"}
    API->>API: get_or_create_session_id() → 生成 sid_abc
    API->>SS: get(sid_abc, "history")
    SS-->>API: null（首次，无记录）
    API->>MM: build_state(raw_text, history=null)
    MM-->>API: AgentState{raw_text, conversation_history=空}
    API->>G: graph.ainvoke(state)
    G->>LLM: parse_intent(raw_text)
    LLM-->>G: ParsedIntent{location=陆家嘴, budget=4000...}
    G-->>API: final_state{recommendations=[亚朵,全季,桔子...]}
    API->>MM: summarize(recommendations)
    MM-->>API: "推荐8家: #1亚朵¥380 #2全季¥320 #3桔子¥350..."
    API->>SS: set(sid_abc, "history", ConversationHistory{messages=[user,assistant]})
    API-->>U: SearchResponse + Header{X-Session-Id: sid_abc}

    Note over U,LLM: ═══ 第 2 轮：追问 ═══
    U->>API: POST /search {query: "第二家离地铁远吗", session_id: sid_abc}
    API->>SS: get(sid_abc, "history")
    SS-->>API: ConversationHistory{messages=[第1轮user, 第1轮assistant]}
    API->>MM: build_state("第二家离地铁远吗", history=上述)
    MM-->>API: AgentState{raw_text含history上下文, conversation_history}
    API->>G: graph.ainvoke(state)
    G->>LLM: parse_intent(raw_text, history=[...])
    Note right of LLM: LLM 从 history 中识别<br/>"第二家" = #2全季
    LLM-->>G: ParsedIntent{target_hotel=全季, query_type=位置查询}
    G-->>API: final_state
    API->>MM: summarize(response)
    API->>SS: set(sid_abc, "history", 追加第2轮messages)
    API-->>U: SearchResponse（全季位置信息）
```

### 9.3 滑动窗口截断策略

```mermaid
flowchart LR
    subgraph 完整历史["完整 history（10条消息 = 5轮）"]
        M1["👤 R1-user"]
        M2["🤖 R1-assistant"]
        M3["👤 R2-user"]
        M4["🤖 R2-assistant"]
        M5["👤 R3-user"]
        M6["🤖 R3-assistant"]
        M7["👤 R4-user"]
        M8["🤖 R4-assistant"]
        M9["👤 R5-user"]
        M10["🤖 R5-assistant"]
    end

    subgraph 窗口["滑动窗口 K=3 → 保留最近6条"]
        M5b["👤 R3-user"]
        M6b["🤖 R3-assistant"]
        M7b["👤 R4-user"]
        M8b["🤖 R4-assistant"]
        M9b["👤 R5-user"]
        M10b["🤖 R5-assistant"]
    end

    M5 -.->|截取| M5b
    M1 -.->|丢弃| X["🗑️ 超出窗口"]
    M2 -.->|丢弃| X
    M3 -.->|丢弃| X
    M4 -.->|丢弃| X

    style X fill:#ffebee
    style 窗口 fill:#e8f5e9
```

---

## 10. 关键代码设计（伪代码 + 接口定义）

### 10.1 新建文件：`src/core/memory.py` — 记忆管理器

```python
"""会话记忆管理器 — 负责 history 的读取、截断、追加、摘要生成

职责边界：
    1. 从 SessionStore 读写 ConversationHistory
    2. 滑动窗口截断（保留最近 K 轮）
    3. 将 assistant 回复压缩为摘要后存入 history
    4. 构建带 history 上下文的 AgentState

不负责：
    - 不负责 session_id 的生成/校验（由 session.py 负责）
    - 不负责 LangGraph 图结构（graph.py 不动）
    - 不负责 LLM 调用（仅调用摘要 Skill）
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, Field
from typing import Literal

from src.core.session import SessionStore
from src.core.types import ParsedIntent, Recommendation

logger = logging.getLogger(__name__)

# ── 配置常量 ──────────────────────────────────────────────────────────────────

MAX_TURNS: int = 3          # 滑动窗口：保留最近 3 轮（6 条消息）
HISTORY_STORE_KEY = "conversation_history"


# ── 数据模型 ──────────────────────────────────────────────────────────────────

class Message(BaseModel):
    """单条对话消息"""
    role: Literal["user", "assistant"]
    content: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: dict = Field(default_factory=dict)


class ConversationHistory(BaseModel):
    """会话完整记忆体"""
    session_id: str
    messages: list[Message] = Field(default_factory=list)
    latest_intent: Optional[ParsedIntent] = None
    latest_results: list[str] = Field(default_factory=list)  # hotel_id 列表


# ── 记忆管理器 ────────────────────────────────────────────────────────────────

class MemoryManager:
    """会话记忆的读写与截断管理"""

    def __init__(self, store: SessionStore, max_turns: int = MAX_TURNS):
        self._store = store
        self._max_turns = max_turns

    def load(self, session_id: str) -> Optional[ConversationHistory]:
        """从 SessionStore 加载 history；不存在或已过期返回 None"""
        raw = self._store.get(session_id, HISTORY_STORE_KEY)
        if raw is None:
            return None
        if isinstance(raw, ConversationHistory):
            return raw
        # 兼容序列化后的 dict
        return ConversationHistory.model_validate(raw)

    def save(self, history: ConversationHistory) -> None:
        """将 history 写回 SessionStore（自动续期 TTL）"""
        self._store.set(history.session_id, HISTORY_STORE_KEY, history)

    def get_or_create(self, session_id: str) -> ConversationHistory:
        """加载已有 history 或创建空白 history"""
        existing = self.load(session_id)
        if existing is not None:
            return existing
        return ConversationHistory(session_id=session_id)

    def append_user_message(self, history: ConversationHistory, content: str) -> None:
        """追加用户消息"""
        history.messages.append(Message(role="user", content=content))

    def append_assistant_summary(
        self,
        history: ConversationHistory,
        recommendations: list[Recommendation],
        intent: Optional[ParsedIntent] = None,
    ) -> None:
        """将推荐结果压缩为摘要后追加到 history"""
        summary = self._build_summary(recommendations)
        history.messages.append(
            Message(
                role="assistant",
                content=summary,
                metadata={"recommendation_count": len(recommendations)},
            )
        )
        # 更新最近一次意图和结果 ID（用于指代消解）
        if intent:
            history.latest_intent = intent
        history.latest_results = [r.hotel.id for r in recommendations[:10]]

    def truncate(self, history: ConversationHistory) -> ConversationHistory:
        """滑动窗口截断：只保留最近 max_turns 轮（每轮 = 1 user + 1 assistant）"""
        max_messages = self._max_turns * 2
        if len(history.messages) > max_messages:
            history.messages = history.messages[-max_messages:]
        return history

    def build_history_prompt(self, history: ConversationHistory) -> str:
        """将 history 格式化为可注入 LLM prompt 的文本"""
        if not history.messages:
            return ""
        lines = ["[对话历史]"]
        for msg in history.messages:
            prefix = "用户" if msg.role == "user" else "助手"
            lines.append(f"{prefix}: {msg.content}")
        # 附加指代映射（关键！）
        if history.latest_results:
            mapping = ", ".join(
                f"#{i+1}={hid}" for i, hid in enumerate(history.latest_results)
            )
            lines.append(f"[上轮推荐编号映射] {mapping}")
        return "\n".join(lines)

    @staticmethod
    def _build_summary(recommendations: list[Recommendation]) -> str:
        """将推荐列表压缩为 ≤100 tokens 的摘要文本"""
        if not recommendations:
            return "未找到符合条件的酒店。"
        parts = [f"推荐了{len(recommendations)}家酒店:"]
        for r in recommendations[:5]:  # 最多展示前 5 家
            h = r.hotel
            price_str = ""
            if h.prices:
                min_price = min(p.price for p in h.prices)
                price_str = f"¥{min_price:.0f}"
            parts.append(f"#{r.rank} {h.name}({price_str})")
        return " ".join(parts)
```

### 10.2 修改文件：`agents/coordinator.py` — parse_intent_node 接入 history

```python
# ── 变更点：parse_intent_node 增加 history 上下文 ──

async def parse_intent_node(state: AgentState) -> dict[str, Any]:
    raw_text = state["raw_text"]
    
    # ▼▼▼ 新增：从 state 中读取对话历史，拼接到 LLM 输入 ▼▼▼
    history = state.get("conversation_history")
    if history and history.messages:
        from src.core.memory import MemoryManager
        history_prompt = MemoryManager.build_history_prompt(
            MemoryManager, history  # 静态方法也可直接调用
        )
        # 将 history 注入到 raw_text 前面，让 LLM 看到上下文
        enriched_input = f"{history_prompt}\n\n[当前用户输入] {raw_text}"
    else:
        enriched_input = raw_text
    # ▲▲▲ 新增结束 ▲▲▲

    skill = ExtractHotelInfo()
    result = await skill.execute(user_input=enriched_input)  # 原为 raw_text
    
    # ... 后续逻辑不变 ...
```

### 10.3 修改文件：`api/routes/search.py` — 搜索接口接入记忆

```python
# ── 变更点：search_hotels 函数增加 memory 读写 ──

from src.core.memory import MemoryManager
from src.core.session import get_store, get_or_create_session_id

@router.post("/search", response_model=SearchResponse)
async def search_hotels(
    request: SearchRequest,
    session_id: str = Depends(get_or_create_session_id),  # ← 新增
) -> SearchResponse:
    query_id = uuid.uuid4().hex[:12]
    store = get_store()
    memory = MemoryManager(store)

    # ▼▼▼ 新增：读取 history ▼▼▼
    history = memory.get_or_create(session_id)
    memory.append_user_message(history, request.query)
    history = memory.truncate(history)
    # ▲▲▲ 新增结束 ▲▲▲

    initial_state: AgentState = {
        "raw_text": request.query,
        "user_id": request.user_id,
        "conversation_history": history,          # ← 新增字段
        # ... 其余字段不变 ...
    }

    final_state = await graph.ainvoke(initial_state)

    # ▼▼▼ 新增：写回 history ▼▼▼
    recommendations = final_state.get("recommendations", [])
    memory.append_assistant_summary(
        history,
        recommendations,
        intent=final_state.get("parsed_intent"),
    )
    memory.save(history)
    # ▲▲▲ 新增结束 ▲▲▲

    return SearchResponse(query_id=query_id, ...)
```

### 10.4 修改文件：`api/schemas/search_schema.py` — 请求体增加 session_id

```python
class SearchRequest(BaseModel):
    query: str = Field(description="用户自然语言描述")
    user_id: Optional[str] = Field(default=None, description="用户 ID（可选）")
    session_id: Optional[str] = Field(default=None, description="会话 ID（追问时携带）")
    # ↑ 新增：前端首次搜索不传，后续追问携带第一次返回的 session_id
```

### 10.5 修改文件：`agents/state.py` — AgentState 新增字段

```python
# 在 AgentState(TypedDict, total=False) 中新增：

from src.core.memory import ConversationHistory  # 新增 import

class AgentState(TypedDict, total=False):
    # ── 用户输入 ──
    raw_text: str
    user_id: Optional[str]

    # ── 会话记忆（新增） ──
    conversation_history: Optional[ConversationHistory]   # ← 新增

    # ... 其余字段完全不变 ...
```

---

## 11. 异常处理与降级策略

### 11.1 防御性设计矩阵

| 异常场景 | 触发条件 | 降级策略 | 用户感知 |
|---------|---------|---------|---------|
| session_id 不存在 | 前端首次访问或 ID 被篡改 | 生成新 session_id，走首次搜索流程 | 无感知 |
| history 已过期 | 超过 TTL（30 分钟） | `SessionStore.get()` 返回 null → 降级为首次搜索 | 无感知（可能需要重新描述需求） |
| history 反序列化失败 | 存储格式不兼容（版本升级） | catch `ValidationError` → 清空 history → 首次搜索 | 无感知 |
| LLM 指代消解失败 | "第二家"但 history 中无推荐记录 | LLM 无法理解 → 触发追问"您是指哪家酒店？" | 多一轮追问 |
| 并发写入冲突 | 同 session 快速连续请求 | `InMemorySessionStore` 已有 `RLock` → 串行化写入 | 无感知（单 worker） |
| 摘要生成失败 | `_build_summary()` 异常 | 降级为存储 "推荐了N家酒店"（无详情） | history 精度降低 |

### 11.2 错误处理伪代码

```python
# 在 search_hotels 中的 memory 操作全部包裹 try-except

try:
    history = memory.get_or_create(session_id)
    memory.append_user_message(history, request.query)
    history = memory.truncate(history)
except Exception as e:
    logger.warning("Memory load failed, fallback to stateless: %s", e)
    history = ConversationHistory(session_id=session_id)

# ... graph.ainvoke ...

try:
    memory.append_assistant_summary(history, recommendations, intent)
    memory.save(history)
except Exception as e:
    logger.warning("Memory save failed, non-blocking: %s", e)
    # 不影响主流程，用户仍能拿到本轮结果
```

**核心原则**：记忆模块的任何异常**绝不阻断主搜索流程**，最多降级为无记忆的单轮搜索。

---
---

# Part III：变更影响报告

## 12. 变更清单（Change Manifest）

### 12.1 新建文件

| 文件路径 | 职责 | 行数估计 |
|---------|------|---------|
| `src/core/memory.py` | MemoryManager + Message / ConversationHistory 数据模型 | ~150 行 |
| `tests/unit/test_memory.py` | MemoryManager 单元测试 | ~120 行 |
| `tests/integration/test_memory_search.py` | 记忆 + 搜索集成测试 | ~80 行 |

### 12.2 修改文件

| 文件路径 | 修改点 | 改动规模 | 风险等级 |
|---------|--------|---------|---------|
| `src/agents/state.py` | 新增 `conversation_history` 字段（1 行） + import（1 行） | **2 行** | 🟢 极低 |
| `src/agents/coordinator.py` | `parse_intent_node` 增加 history 注入逻辑 | **+12 行** | 🟡 中（涉及 LLM 输入格式） |
| `src/api/routes/search.py` | `search_hotels` 增加 memory 读写 | **+20 行** | 🟡 中（主入口改动） |
| `src/api/schemas/search_schema.py` | `SearchRequest` 增加 `session_id` 字段 | **1 行** | 🟢 极低 |
| `DEV_SPEC.md` | 新增 Phase F 章节、更新目录/模块/API/配置 | **+80 行** | 🟢 低（文档） |

### 12.3 不触碰的文件（隔离确认）

| 文件 | 确认不改的理由 |
|------|-------------|
| `src/agents/graph.py` | 图结构不变，conversation_history 通过 AgentState 自然流入各节点 |
| `src/agents/price_agent.py` | 不读 history，不受影响 |
| `src/agents/review_agent.py` | 不读 history，不受影响 |
| `src/agents/visual_agent.py` | 不读 history，不受影响 |
| `src/core/session.py` | 完全复用，零改动 |
| `src/core/scoring.py` | 评分逻辑独立，不受影响 |
| `src/core/types.py` | 核心类型不变 |
| `src/core/settings.py` | 配置加载不变（Phase 1 用硬编码常量） |
| `src/skills/*` | 所有 Skill 不变 |
| `src/rag/*` | RAG 模块不变 |
| `src/libs/*` | 外部服务层不变 |
| `src/mcp_server/*` | MCP 层不变 |
| `frontend/*` | 前端不变（session_id 通过 Header 自动传递，前端已存 localStorage） |
| `tests/golden/*` | 现有 golden test 不受影响 |

---

## 13. 风险评估与缓解

### 13.1 风险矩阵

| 风险 | 概率 | 影响 | 缓解措施 |
|------|------|------|---------|
| **LLM 输入格式变化导致意图解析退化** | 中 | 高 | 增加 golden test 覆盖带 history 的场景；A/B 对比有无 history 的解析质量 |
| **history 序列化体积过大** | 低 | 中 | 摘要策略 + 窗口截断双保险；监控 `SessionStore._data` 内存占用 |
| **并发安全在多 worker 下失效** | 低（Phase 1 单 worker） | 中 | Phase 2 迁移 Redis + Lua script |
| **session_id 通过 Header 传递不可靠** | 低 | 中 | 前端 `localStorage` 持久化 + 后端容忍丢失（降级为首次搜索） |
| **指代消解误判（"第二家"指向错误酒店）** | 中 | 低 | history 中明确带编号映射；LLM 不确定时触发追问而非猜测 |

### 13.2 回归验证计划

```
Phase F 合并前必须通过的测试：

1. 现有测试不破坏
   ├── tests/golden/test_golden_scenarios.py    （10 cases 全绿）
   ├── tests/unit/*                             （全部通过）
   └── tests/integration/*                      （全部通过）

2. 新增测试全通过
   ├── tests/unit/test_memory.py
   │   ├── test_create_empty_history
   │   ├── test_append_user_message
   │   ├── test_append_assistant_summary
   │   ├── test_truncate_within_limit
   │   ├── test_truncate_exceeds_limit
   │   ├── test_build_history_prompt
   │   ├── test_build_summary_empty
   │   ├── test_build_summary_with_recommendations
   │   └── test_load_save_roundtrip
   │
   └── tests/integration/test_memory_search.py
       ├── test_first_search_creates_history
       ├── test_followup_with_session_id
       ├── test_expired_session_fallback
       ├── test_cross_session_isolation
       └── test_concurrent_same_session
```

---

## 14. 实施路线图

| 步骤 | 任务 | 预计耗时 | 依赖 |
|------|------|---------|------|
| F1 | 创建 `src/core/memory.py`（Message + ConversationHistory + MemoryManager） | 2h | 无 |
| F2 | 编写 `tests/unit/test_memory.py`（9 个用例） | 1.5h | F1 |
| F3 | 修改 `agents/state.py`（+2 行） | 10min | F1 |
| F4 | 修改 `api/schemas/search_schema.py`（+1 行） | 5min | 无 |
| F5 | 修改 `api/routes/search.py`（+20 行，memory 读写） | 1h | F1, F3, F4 |
| F6 | 修改 `agents/coordinator.py`（+12 行，history 注入） | 1h | F1, F3 |
| F7 | 编写 `tests/integration/test_memory_search.py`（5 个用例） | 1.5h | F5, F6 |
| F8 | 运行全量回归测试 + 修复 | 1h | F7 |
| F9 | 更新 DEV_SPEC.md | 30min | F8 |
| **总计** | | **~9h** | |