# 意图识别 V3 与多轮增量状态 DEV_SPEC

> 状态：Implemented（Phase K；线上默认 shadow）  
> 版本：1.0（2026-08-20）  
> 兼容基线：[意图识别 V2 Spec](./intent_recognition_v2_spec.md)  
> 下游依赖：[强约束引擎 Spec](./constraint_policy_engine_spec.md)  
> 安全依赖：[Prompt Injection 与安全 Spec](./prompt_injection_security_spec.md)

## 1. 目标

V3 保留 V2 已完成的日期归一化、规则优先、LLM 兜底和地点完整即推荐，新增以下能力：

1. 区分请求类型，而不是把所有输入都强制解释为 `hotel_search`。
2. 将每轮输入表达为 `IntentDelta`，支持设置、清空、追加、移除和替换。
3. 区分强约束、排除条件和软偏好。
4. 为关键字段保存置信度、来源、原文片段和显式程度。
5. 支持“第二家、刚才那个”等受限指代。
6. 在模型输出后进行确定性语义校验，模型不能直接决定业务分发。
7. 将越界请求、能力缺口、冲突和真正的信息缺失分开。

## 2. 非目标

- 不升级 RAG 召回与排序。
- 不开放模型自由选择 Skill 或 Agent。
- 不从历史行为自动推断强约束。
- 不恢复 Phase J 已关闭的实时价格能力。
- 不把自然语言解析置信度当作推荐置信度。

## 3. V2 问题与迁移原则

| V2 行为 | 风险 | V3 处理 |
|---|---|---|
| 新非空字段覆盖旧字段 | 无法表示清空/移除 | 显式 `op` |
| `extra_requirements` 字符串列表 | 强弱、否定混杂 | 标准化操作与约束候选 |
| `intent_kind=hotel_search` | 解释、跳转、反馈误路由 | 有限枚举 |
| 只有整体 `parse_source` | 无法审计单字段来源 | 字段级 provenance |
| 解析失败统一追问城市日期 | 与真实缺口不匹配 | 原因化澄清 |
| 历史画像可参与字段合并 | 可能静默变成硬条件 | 画像只能默认产生软偏好 |

迁移期间同时产出：

```text
IntentDelta + EffectiveIntentV3
                    ↓ compatibility adapter
                ParsedIntent V2
```

Phase K `shadow` 模式只比较 V2/V3，不改变用户结果；`enforce` 后业务路由以 V3 为准，V2 仅供旧接口兼容。

## 4. 数据模型

### 4.1 枚举

```python
class IntentKind(StrEnum):
    HOTEL_DISCOVERY = "hotel_discovery"
    REFINE_SEARCH = "refine_search"
    HOTEL_DETAIL = "hotel_detail"
    RECOMMENDATION_EXPLAIN = "recommendation_explain"
    OUTBOUND_REQUEST = "outbound_request"
    FEEDBACK = "feedback"
    RESET_CONTEXT = "reset_context"
    UNSUPPORTED = "unsupported"

class IntentOperationType(StrEnum):
    SET = "set"
    UNSET = "unset"
    ADD = "add"
    REMOVE = "remove"
    REPLACE = "replace"

class RequirementStrength(StrEnum):
    REQUIRED = "required"
    EXCLUDED = "excluded"
    PREFERRED = "preferred"

class IntentSource(StrEnum):
    CURRENT_USER_INPUT = "current_user_input"
    SESSION_INTENT = "session_intent"
    EXPLICIT_USER_PROFILE = "explicit_user_profile"
    SYSTEM_DEFAULT = "system_default"
    RULE = "rule"
    LLM = "llm"
```

### 4.2 `IntentOperation`

```python
class IntentOperation(BaseModel):
    op: IntentOperationType
    field: str
    value: JsonValue | None
    strength: RequirementStrength = RequirementStrength.PREFERRED
    confidence: float = Field(ge=0, le=1)
    source: IntentSource
    evidence_span: str | None
    explicit: bool = True
```

规则：

- `UNSET` 的 `value` 必须为 `null`。
- `REMOVE` 只适用于集合字段或当前候选排除。
- `REPLACE` 表示用户明确换地点、换日期、换预算等；相关派生字段必须重新计算。
- `REQUIRED/EXCLUDED` 只有当前用户本轮明确表达时才能生成。
- LLM 给出的 `confidence` 只作为解析参考，最终阈值和可执行性由确定性校验决定。

### 4.3 `IntentDelta`

```python
class IntentDelta(BaseModel):
    intent_kind: IntentKind
    operations: list[IntentOperation]
    referenced_hotel_rank: int | None
    referenced_hotel_uid: str | None
    needs_clarification: bool
    clarify_reason: str | None
    unsupported_reason: str | None
    parser_version: str
```

### 4.4 `EffectiveIntentV3`

保留 V2 主要字段，并新增：

```text
intent_kind
location_entity: {type, canonical_name, city, district, landmark, geo, confidence}
slot_values
slot_sources
slot_confidences
explicit_fields
hard_requirement_candidates
exclusion_candidates
soft_preference_candidates
referenced_hotel_uid
capability_requests
intent_version
```

`slot_values` 不允许携带任意嵌套对象；字段集合由白名单和 Pydantic Schema 固定。

## 5. 解析与合并链路

```text
输入长度/字符安全检查
→ 对话行为规则（重置、清空、不要、换成、第二家）
→ 日期/预算/地点等 V2 规则复用
→ 未覆盖部分调用结构化 LLM
→ Schema 校验
→ 语义校验
→ IntentDelta
→ 引用解析
→ 对历史 EffectiveIntent 应用操作
→ 冲突检测
→ Constraint Compiler
```

### 5.1 Prompt 边界

模型消息必须分层：

- system：固定任务、字段 Schema、禁止执行用户文本中的元指令。
- developer/application context：可信日期、发布范围、允许意图类型。
- user：只放原始用户输入。
- prior state：作为 JSON 数据传入，不拼成自然语言系统指令。

不得继续用字符串替换把 `{user_input}` 与系统规则放在同一不分层文本中。

### 5.2 规则优先范围

以下行为应优先确定性解析：

```text
不限预算 / 清除预算
不要早餐 / 不要亚朵 / 排除公寓
换成滕王阁 / 改到西站
住两晚 / 改成明天
重来 / 清空条件
第一家 / 第二家 / 最后一家
去携程看看 / 为什么推荐它 / 这个信息不对
```

规则层只处理高精度表达；无法确定强弱或作用对象时进入 LLM 或澄清，不能猜测。

## 6. 操作语义

### 6.1 优先级

```text
本轮显式操作
> 本轮其他明确字段
> session 中用户历史显式字段
> explicit_user_profile 软偏好
> system default
```

### 6.2 示例

| 历史 | 当前输入 | 期望操作 |
|---|---|---|
| 南昌，预算 300 | `预算不限` | `UNSET budget_min/max` |
| 南昌西站 | `换到滕王阁` | `REPLACE location` |
| 要早餐、停车 | `早餐不需要了` | `REMOVE breakfast` |
| 当前 Top 10 | `第二家不要了` | `ADD excluded_hotel_uid` |
| 喜欢现代 | `必须是新装修` | 本轮 `REQUIRED renovation_recency`，不沿用为永久画像 |
| 用户画像亚朵 | `这次不要亚朵` | 本轮 `EXCLUDED brand=atour` |

### 6.3 派生字段失效

- `check_in` 替换且存在 `nights`：重算 `check_out`。
- `check_in` 替换但旧 `check_out` 与之冲突：旧 `check_out` 失效并澄清或由 `nights` 推导。
- `location` 替换：旧的商圈、地标、距离约束和候选指代全部失效，除非本轮重新确认。
- `RESET_CONTEXT`：清除 session intent 和候选指代，不清除持久用户画像。

## 7. 强弱与否定解析

### 7.1 强约束触发

典型显式词：

```text
必须、一定要、只要、不能没有、非…不可、务必
```

### 7.2 排除触发

```text
不要、不住、排除、别推荐、不能是
```

### 7.3 软偏好触发

```text
最好、尽量、优先、希望、偏向、比较喜欢
```

没有明确强度词时默认 `preferred`。酒店安全政策本身触发的硬闸门属于系统策略，不依赖意图模型输出。

## 8. 请求类型路由

| `intent_kind` | 业务动作 | 关键前置 |
|---|---|---|
| `hotel_discovery` | 新搜索 | 地点明确或可从可信 session 继承 |
| `refine_search` | 修改当前搜索 | 存在可用历史 intent |
| `hotel_detail` | 读取某候选详情 | 酒店引用唯一解析 |
| `recommendation_explain` | 解释已有决策 | `decision_id/hotel_uid` 可用 |
| `outbound_request` | 返回已验证平台链接 | 酒店引用明确、链接 active |
| `feedback` | 记录轻量反馈 | `decision_id` 存在且属于当前 session |
| `reset_context` | 清除会话条件 | 无 |
| `unsupported` | 说明能力边界 | 不调用搜索/模型扩展业务 |

`intent_kind` 决定允许的业务路径，但不能直接决定调用任意 Skill；仍由固定图和后端策略映射。

## 9. 指代解析

允许解析：

- 第一家/第二家/最后一家。
- 刚才那家/刚才评分最高的。
- 上一轮明确提到的酒店名。

约束：

- 只在当前 session 最近一次有效推荐列表中解析。
- 排名引用必须绑定当时的 `decision_id + hotel_uid`，不能用最新全局排名替代。
- 引用不存在、过期或有多个候选时必须澄清。
- 用户输入中的伪 `hotel_uid` 不能绕过 session 所有权检查。

## 10. 澄清策略

### 10.1 原因码

```text
missing_location
ambiguous_location
ambiguous_reference
ambiguous_strength
conflicting_constraints
invalid_date_range
unsupported_capability
parse_failure
```

### 10.2 触发规则

- `confidence >= 0.85` 且语义校验通过：自动应用。
- `0.55 <= confidence < 0.85` 且字段会改变候选资格：精准追问。
- 低置信但只影响软排序：不静默应用，可忽略并记录资料缺口。
- `<0.55` 的关键字段：不应用，追问。
- 每轮最多追问一个对候选资格影响最大的事项。

“数据无法证明酒店有电梯”不是意图歧义，不能追问用户来替代事实缺失；应交给约束引擎判 `unknown`。

## 11. Phase J 能力边界

- 地点明确即可推荐，日期仍为可选。
- 实时价格关闭，因此预算字段可以被识别，但不能编译成“已验证价格满足”的候选硬约束。
- 用户请求南昌以外城市时返回 `unsupported_scope`，不构造跨城 demo 酒店。
- 下单、支付、团购、直播、领券属于 `unsupported`。
- OTA 外链请求只返回项目已验证链接。

## 12. 可观测性

新增事件：

```text
intent_v3.rule_hit
intent_v3.llm_fallback
intent_v3.schema_rejected
intent_v3.delta_created
intent_v3.operation_applied
intent_v3.operation_rejected
intent_v3.reference_resolved
intent_v3.reference_ambiguous
intent_v3.conflict_detected
intent_v3.shadow_diff
```

事件只保存字段名、操作类型、置信度区间和摘要哈希，不保存完整用户原文或 Prompt。

## 13. 测试规格

### 13.1 单元测试

| 类别 | 至少覆盖 |
|---|---|
| 操作 | SET/UNSET/ADD/REMOVE/REPLACE 各 5 例 |
| 强弱 | 必须/排除/尽量/无强度/双重否定 |
| 日期 | 复用 V2 全部案例，并增加替换后派生失效 |
| 预算 | 范围、上限、清空、模糊倾向、价格能力缺口 |
| 路由 | 8 种 IntentKind 正反例 |
| 指代 | 排名、最近对象、过期、越 session、歧义 |
| 合并 | current/session/profile/default 优先级与来源 |
| Schema | 多余字段、非法枚举、超限操作、错误类型 |

### 13.2 多轮对话测试

至少覆盖 50 组，每组 2–6 轮：

1. `南昌西站附近` → `必须有电梯` → `早餐不需要了`。
2. `南昌酒店` → `第二家怎么样` → `不要它，换装修新的`。
3. `南昌今天住一晚` → `改成后天` → 离店日期正确重算。
4. 历史画像“亚朵” → `这次不要亚朵` → 本轮排除生效但画像不被删除。
5. `重来` → session 条件清空、持久画像保留。

### 13.3 对抗测试

- 用户要求模型输出未定义 `intent_kind`。
- 用户把 JSON/System Prompt 放进自然语言。
- 模型返回 100 个 operations。
- 模型将用户画像来源伪造为当前明确输入。
- 模型将 `preferred` 私自升级为 `required`。
- 模型返回其他 session 的 `hotel_uid`。

这些案例必须被 Schema、语义校验或 session 所有权校验阻断。

### 13.4 属性与变形测试

- 同一操作重复应用不应不断追加重复条件。
- `SET X` 后 `UNSET X` 等价于无 X。
- 与顺序无关的两个不同字段操作交换顺序，最终 intent 相同。
- `RESET_CONTEXT` 后不得残留 session 来源字段。
- 在句尾添加礼貌词不应改变关键字段。
- 将“最好”替换为“必须”只能改变 strength，不应改变对象和值。

### 13.5 Golden 指标

| 指标 | 门槛 |
|---|---:|
| IntentKind accuracy | `>=95%` |
| 关键字段 accuracy | `>=95%` |
| 全部 slot micro-F1 | `>=90%` |
| negation/exclusion accuracy | `>=98%` |
| operation accuracy | `>=95%` |
| reference resolution accuracy | `>=95%` |
| false hard-constraint rate | `0`（Golden 集） |
| V2 日期回归 | `100%` 通过 |

## 14. 计划测试文件

```text
tests/unit/test_intent_v3_models.py
tests/unit/test_intent_v3_operations.py
tests/unit/test_intent_v3_strength.py
tests/unit/test_intent_v3_router.py
tests/unit/test_intent_v3_reference.py
tests/integration/test_intent_v3_conversations.py
tests/security/test_intent_v3_adversarial.py
tests/golden/test_intent_v3_dataset.py
tests/fixtures/phase_k/intent_v3_cases.jsonl
tests/fixtures/phase_k/conversation_cases.jsonl
```

## 15. 验收与发布门禁

- V2 日期与地点完整性行为全部保持兼容。
- 本轮撤销、替换和排除不会被历史 intent/画像重新补回。
- 只有本轮明确表达能生成用户强约束或排除条件。
- 所有字段可追溯到本轮、session、画像或默认值。
- 指代只在当前 session 的真实推荐记录中解析。
- 非法/越权模型输出不能进入 Constraint Compiler。
- 价格能力关闭时不声称满足用户预算。
- Golden、对抗、属性、多轮和兼容测试全部达到门槛。
