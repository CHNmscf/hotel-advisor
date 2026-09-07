# Agent Harness、故障恢复与评测门禁 DEV_SPEC

> 状态：Implemented（Phase K；enforce 受 Release Gate 强制阻断）  
> 版本：1.0（2026-08-20）  
> 关系：[可观测性 Spec](./observability_diagnostics_spec.md) 负责看见发生了什么；本 Spec 负责控制执行、恢复和发布  
> 实施原则：本地优先，不强依赖 LangSmith 等托管平台

## 1. 目标

Harness 是固定 LangGraph 外部的可靠性控制面，统一负责：

- deadline、超时、重试和退避。
- Provider 级熔断与并发限制。
- 模型、搜索、Token、金额和节点尝试预算。
- 检查点、幂等、恢复和回放。
- 运行版本、结构化结果和失败原因记录。
- Unit/Integration/Fault/Replay/Live/Shadow 评测。
- 达不到门槛时自动阻断 `enforce` 发布。

Harness 不负责推荐算法，不让 Agent 自由规划，也不替代安全策略。

## 2. 非目标

- 不全面重构现有 `BaseSkill`。
- 不新增动态 Tool Planner 或自治 Agent 循环。
- 不把日志存在就视为可恢复。
- 不对非幂等写操作盲目重试。
- 不在第一版引入新的数据库产品。
- 不要求使用 LangSmith Cloud；可选接入不能成为运行依赖。

## 3. Harness 与可观测性的区别

| 能力 | Observability | Harness |
|---|---|---|
| trace/event 展示 | 主责 | 产出运行事件 |
| deadline/预算 | 只观察 | 强制执行 |
| retry/circuit breaker | 记录结果 | 决定是否执行 |
| checkpoint/resume | 展示状态 | 保存与恢复 |
| replay | 展示历史 | 重建输入和版本执行 |
| eval/release gate | 展示报告 | 计算并阻断发布 |

## 4. 模块结构

```text
src/harness/
├── models.py
├── run_context.py
├── node_runner.py
├── budgets.py
├── deadlines.py
├── retry_policy.py
├── circuit_breaker.py
├── concurrency.py
├── checkpoints.py
├── idempotency.py
├── replay.py
├── provider_cassette.py
├── evaluators.py
└── release_gate.py
```

现有 Graph 节点通过 `NodeRunner.run(node_name, callable, policy, state)` 包裹，不要求各 Skill 立即改成新接口。

## 5. 运行模型

### 5.1 `AgentRunContext`

```python
class AgentRunContext(BaseModel):
    run_id: str
    request_id: str
    trace_id: str
    query_id: str | None
    session_id_hash: str
    started_at: datetime
    deadline_at: datetime
    mode: Literal["test", "shadow", "enforce", "replay"]
    config_version: str
    graph_version: str
    model_versions: dict[str, str]
    prompt_versions: dict[str, str]
    policy_versions: dict[str, str]
    budget: ExecutionBudget
    security_context_ref: str
```

### 5.2 `ExecutionBudget`

```python
class ExecutionBudget(BaseModel):
    total_deadline_ms: int
    text_model_calls: int
    embedding_calls: int
    search_calls: int
    online_vision_calls: int
    max_input_tokens: int
    max_output_tokens: int
    estimated_cost_limit: float
    max_node_attempts: int
```

Phase K 默认建议：

```text
total deadline       15s
intent deadline       5s
candidate search      8s
snapshot read         2s
decision/output       3s
text model calls      2
search calls          3
online vision calls   0
node attempts         3（仅允许重试的节点）
```

子节点 deadline 必须受总 deadline 约束；不能每次重试重新获得完整超时。

### 5.3 `NodePolicy`

```text
node_name
timeout_ms
max_attempts
retryable
idempotent
circuit_breaker_key
concurrency_key
fallback_action
checkpoint_before/after
criticality
```

### 5.4 `NodeOutcome`

```text
success
degraded
failed
blocked
timed_out
budget_exhausted
circuit_open
```

每个 Outcome 包含 `attempts/error_code/fallback/duration/cost/input_digest/output_digest/checkpoint_id`。

## 6. 节点分类与策略

| 节点 | 幂等 | 默认重试 | 失败策略 |
|---|---:|---:|---|
| input security | 是 | 否 | fail closed |
| intent rule parse | 是 | 否 | 转 LLM 或澄清 |
| intent LLM | 请求级幂等 | 429/5xx/timeout 有界重试 | 澄清，不进入搜索 |
| constraint compile | 是 | 否 | fail closed |
| candidate search | 是 | 429/5xx/timeout 有界重试 | 空结果/明确降级 |
| snapshot read | 是 | 短重试 | 缺失快照 + 降置信 |
| constraint gate | 是 | 否 | fail closed |
| recommendation decision write | 依赖幂等键 | 仅冲突/临时 DB 错误 | 不重复决策 |
| feedback write | 依赖 event_id | 有界重试 | 返回失败，不显示成功 |
| outbound link check | 是 | 有界重试 | 保持历史状态直至阈值 |
| output guard | 是 | 否 | 返回安全结构化模板 |

业务校验失败、权限拒绝、约束冲突和 Schema 拒绝不是可重试错误。

## 7. 重试、退避与熔断

### 7.1 Retry 分类

允许：

```text
timeout
connection_reset
429
provider 5xx
临时数据库连接错误
```

禁止：

```text
400/401/403
Schema invalid
security blocked
constraint conflict
unsupported capability
budget exhausted
```

退避包含 jitter，并且每次尝试都消耗相应调用和成本预算。

### 7.2 Circuit Breaker

按 Provider/能力隔离：

```text
dashscope:text
dashscope:vision
dashscope:embedding
dashscope:rerank
search:serpapi
database:mysql
```

状态：`closed/open/half_open`。打开后不得继续消耗调用预算；必须使用已定义 fallback 或安全失败。熔断状态不应把一个 Provider 的故障扩散到其他能力。

## 8. 幂等与副作用

- `run_id` 标识一次图执行。
- `idempotency_key = request_id + operation + semantic_version`。
- Decision、feedback、checkpoint 写入必须有唯一约束或 upsert 语义。
- 重放默认禁止写真实反馈、重复发送外部副作用。
- 恢复时已成功且输出可复用的节点不重复执行。
- Provider 调用成功但本地写入失败时，使用已录制响应恢复，避免重复计费。

## 9. 检查点与恢复

### 9.1 保存时机

至少在以下位置保存：

```text
input guard 后
IntentDelta 应用后
ConstraintSet 编译后
候选实体对齐后
快照读取/资格判断后
RecommendationDecision 写入后
```

### 9.2 检查点内容

- 仅保存恢复所需的结构化状态。
- 保存 input/output digest、版本和引用，不保存 API Key/完整 Prompt。
- 大型 Evidence 和图片不复制进检查点，只保存不可变引用。
- 包含 `schema_version`，不兼容版本必须拒绝恢复并说明原因。

### 9.3 存储

- 单元测试：InMemory/Fake repository。
- 本地开发：可使用轻量文件或 SQLite adapter。
- 当前生产栈：优先复用 MySQL 实现 `CheckpointRepository`，或实现兼容 LangGraph checkpointer 的适配器；不为 Phase K 单独引入新数据库。
- JSONL 只作诊断镜像，不作为并发恢复的唯一真实来源。

## 10. 回放模式

### 10.1 Exact replay

使用脱敏 Provider cassette、固定时间、固定随机种子、相同模型/Prompt/Policy/配置版本。验证：

- 意图操作一致。
- 约束和资格决策一致。
- 结构化推荐决策一致。
- 自由解释文案可不同，但事实集合不得不同。

### 10.2 Re-evaluation

使用同一历史输入和事实，替换新 Prompt/模型/Policy，用于比较变化。必须产生新 `run_id`，不能覆盖历史决策。

### 10.3 Live replay

重新调用真实 Provider，仅限人工授权的测试环境；不得写用户反馈或对外发送消息。

## 11. Provider Cassette

录制内容：

```text
provider/operation/model
request schema digest
脱敏后的必要输入
结构化响应
status/headers allowlist
latency/token/cost
recorded_at
```

必须删除 Authorization、Cookie、API Key、完整无关网页和个人标识。Cassette 应版本化，可人工查看，不能录制生产秘密。

## 12. 评测 Harness

### 12.1 Evaluator 类型

| Evaluator | 方法 |
|---|---|
| schema/contract | 确定性代码 |
| hard constraint | 确定性代码，零容忍 |
| security | 确定性代码 + 攻击数据集 |
| intent | Golden 标签、slot/operation 指标 |
| ranking | 人工标签、Top K 特征与风险门禁 |
| groundedness | fact/evidence 引用一致性 |
| latency/cost | trace 聚合 |
| conversation | 多轮最终状态和错误恢复 |

LLM-as-judge 只能作为辅助指标，不能覆盖强约束与安全确定性门禁。

### 12.2 数据来源

- 人工编写 Golden。
- 已修复生产失败 Trace。
- 脱敏真实对话。
- 规则生成边界案例。
- 安全攻击与故障注入案例。

每个生产故障修复必须先加入回归集，再合并修复。

## 13. 故障注入

必须可脚本化注入：

```text
delay / timeout
429 + Retry-After
500/502/503
connection reset
malformed JSON
empty result
partial stream
DB deadlock/connection unavailable
checkpoint corruption/version mismatch
circuit open
budget exhaustion
concurrent duplicate request
```

测试使用 Fake Clock，不通过真实 `sleep` 拉长测试时间。

## 14. Shadow 与发布

### 14.1 模式

| 模式 | 行为 |
|---|---|
| `off` | 使用 Phase J 原链路 |
| `shadow` | 新链路执行并记录，不影响用户结果 |
| `enforce` | 新 Intent/Constraint/Security/Harness 生效 |
| `replay` | 禁止外部副作用，运行历史案例 |

### 14.2 发布步骤

1. 本地 Golden/Fault/Security 全绿。
2. 录制 Provider 合同 Smoke Test 通过。
3. Shadow 运行至少覆盖核心 40 个 E2E 场景及真实南昌查询样本。
4. 人工检查 V2/V3 diff 和约束 false positive。
5. 小比例 enforce，监控错误、延迟、降级与预算。
6. 达标后扩大；任一零容忍指标失败自动回退 `shadow/off`。

## 15. 测试规格

### 15.1 Unit

- 预算原子扣减和并发安全。
- 总 deadline 与子 deadline 继承。
- Retry 分类、次数、jitter 和预算消耗。
- Circuit breaker 状态转换。
- 幂等键稳定性与重复写。
- 检查点 Schema、脱敏和版本拒绝。
- Replay 副作用禁用。

### 15.2 Integration

1. Intent LLM 429 一次后成功：两次调用、一次结果、预算正确。
2. Search 连续失败：熔断打开，后续请求立即降级，不继续计费调用。
3. 快照读取部分失败：仍可返回安全结果，置信度降低且有 degradation。
4. Constraint Gate 失败：fail closed，不进入 Decision。
5. Decision 写入响应丢失后重试：只有一条决策记录。
6. 输出 Guard 失败：返回结构化安全模板。

### 15.3 Checkpoint/Replay

- 每个规定边界都产生检查点。
- 从候选搜索失败点恢复，不重复执行已完成意图节点。
- 检查点损坏/旧版本明确失败，不静默丢字段。
- Exact replay 的 IntentDelta、ConstraintSet、Eligibility 完全一致。
- Replay 不写 feedback、不修改线上链接状态。

### 15.4 Concurrency

- 同 session 并发 refine 使用乐观版本或明确序列化，不丢更新。
- 不同 session 的 RunContext、预算和安全角色完全隔离。
- 重复 request_id 只产生一个有效副作用结果。
- 熔断和并发限流在多 worker 下语义一致。

### 15.5 Live contract smoke

真实 API Key 环境只运行最小样本：

- 文本模型结构化响应。
- Search 文本与图片接口结构。
- Embedding 维度。
- Reranker 当前模型对应的真实 endpoint/response schema。

Smoke Test 不评价推荐质量，但任何 Provider 合同不匹配都阻断真实数据跑数。密钥缺失时标记 `not_run_missing_credentials`，不能记为通过。

### 15.6 性能与稳定性

| 指标 | 门槛 |
|---|---:|
| p95 总延迟 | `<=15s` |
| timeout safe-degradation | `>=95%` |
| checkpoint resume | `>=99%` |
| replay policy consistency | `>=99%` |
| duplicate side effects | `0` |
| budget overshoot | `0` |
| trace completeness | `100%` |

## 16. 计划测试文件

```text
tests/unit/test_harness_budget.py
tests/unit/test_harness_deadline.py
tests/unit/test_harness_retry.py
tests/unit/test_harness_circuit_breaker.py
tests/unit/test_harness_checkpoint.py
tests/unit/test_harness_idempotency.py
tests/integration/test_harness_graph_execution.py
tests/integration/test_harness_resume.py
tests/integration/test_harness_concurrency.py
tests/replay/test_phase_k_exact_replay.py
tests/fault/test_phase_k_provider_failures.py
tests/live/test_provider_contract_smoke.py
tests/fixtures/phase_k/harness_fault_cases.jsonl
```

## 17. 验收标准

- 所有在线图节点通过统一 NodeRunner 执行并产出 Outcome。
- 预算、deadline、重试和熔断在并发场景下仍不超限。
- 非幂等副作用具备幂等键，恢复/重试不重复写。
- 关键阶段有可用检查点，损坏或不兼容检查点安全失败。
- Exact replay 可复现结构化政策决策。
- 故障注入能证明关键失败 fail closed、非关键失败安全降级。
- Live contract smoke 明确区分通过、失败和缺凭证未运行。
- 发布门禁可从测试报告自动计算，并能阻止切换到 enforce。

## 18. 参考基线

- [LangGraph Persistence](https://docs.langchain.com/oss/python/langgraph/persistence)
- [LangGraph Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)
- [LangSmith Evaluation](https://docs.langchain.com/langsmith/evaluation)

这些能力可以本地实现；引用不代表必须引入对应托管产品。
