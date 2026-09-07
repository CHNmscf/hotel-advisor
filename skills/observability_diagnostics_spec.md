# 可观测性与诊断面板规格文档

> Phase K 关系：本规格负责事件记录、查询与展示；[Agent Harness Spec](./agent_harness_reliability_spec.md) 负责预算、重试、熔断、检查点、恢复、回放和发布门禁。记录到日志不等于执行已受控制。

## 1. 背景

当前系统已有搜索、Multi-Agent、RAG、模型调用和测试体系，但一次搜索或一次测试失败后，很难快速判断问题发生在 API、意图解析、候选搜索、价格评分、评价 RAG、视觉分析、聚合排序、模型调用还是测试用例本身。

本规格补充一套轻量本地可观测能力：后端记录结构化诊断事件，测试输出诊断报告，前端提供一个低调入口弹出可视化面板。

## 2. 目标

- 为每次搜索、流式搜索、追问搜索生成 `trace_id` 与 `query_id`。
- 记录 API、Agent、RAG、LLM、reranker 和测试用例的结构化事件。
- 通过诊断 API 提供 summary、query trace、event list、latest test report。
- 在前端右下角提供低调诊断按钮，点击后用简图展示运行状态。
- 不改变推荐算法、RAG 排序、用户偏好、MCP 工具和业务响应结构的既有行为。

## 3. 非目标

- 不引入 Grafana、Prometheus server、OpenTelemetry collector。
- 不新增数据库迁移，第一版使用本地 JSONL 和 JSON 报告。
- 不记录完整用户输入、完整 prompt、完整模型输出或任何 API key。
- 不重写现有页面，只增加弹窗入口。

## 4. 事件模型

事件统一写入 `./data/diagnostics/events.jsonl`，字段为：

```json
{
  "event_id": "string",
  "trace_id": "string|null",
  "query_id": "string|null",
  "timestamp": "ISO-8601 UTC",
  "component": "api|agent|rag|llm|constraint|security|harness|test",
  "operation": "string",
  "status": "ok|degraded|error",
  "duration_ms": 0,
  "summary": "string",
  "error_type": "string|null",
  "error_message": "string|null",
  "fallback_reason": "string|null",
  "run_id": "string|null",
  "node_run_id": "string|null",
  "attempt": 1,
  "checkpoint_id": "string|null",
  "config_version": "string|null",
  "policy_versions": {},
  "metrics": {}
}
```

敏感字段以长度和短哈希存储，例如 `{"length": 128, "sha256": "..."}`。

## 5. 诊断 API

- `GET /api/diagnostics/summary`：返回最近事件数量、成功率、错误率、平均耗时、P95、估算成本、RAG 命中率和最近错误。
- `GET /api/diagnostics/latest`：返回最近一个 `query_id` 的完整事件链路。
- `GET /api/diagnostics/queries/{query_id}`：返回指定查询的完整链路。
- `GET /api/diagnostics/events`：支持按 `query_id`、`trace_id` 和 `limit` 查看事件。
- `GET /api/diagnostics/tests/latest`：返回最近 pytest 诊断报告。
- `GET /metrics`：返回 Prometheus 文本格式的核心指标。

安全要求：生产环境上述接口必须经过管理员认证或网络隔离，不能因为前端存在诊断入口就公开内部事件、错误和指标。开发/内测入口由 Feature Flag 控制，默认不进入公开构建。

## 6. 前端展示

前端在全局布局右下角展示一个低调 `Activity` 图标按钮。点击后打开 `DiagnosticsPanel` 弹窗，包含：

- 成功率/错误率环形图。
- P95 耗时和估算成本指标卡。
- API 与 Agent 链路时间线。
- RAG 命中与降级状态条。
- pytest 分组结果柱状图。
- 最近错误摘要。

空数据时显示“暂无诊断数据，运行一次搜索或测试后刷新”。后端错误时只展示弹窗错误状态，不影响主流程。

## 7. 测试诊断输出

pytest 在 session 结束时生成：

```text
reports/diagnostics/latest.json
```

报告包含 `run_id`、运行状态、开始/结束时间、通过/失败/跳过数量、按 unit/integration/e2e/golden 分组结果、失败异常摘要，以及最近诊断事件。

## 8. 验收标准

- 运行搜索后，`/api/diagnostics/latest` 能看到 API、Agent、RAG 或 LLM 事件。
- RAG dense/hybrid/rerank 的命中、空结果和 fallback 会留下结构化原因。
- 运行 pytest 后生成 `reports/diagnostics/latest.json`。
- 前端右下角按钮可打开诊断面板，图表能展示正常、空数据和错误状态。
- `SearchResponse` 和 SSE 事件可选返回 `trace_id`，现有字段保持兼容。

## 9. Phase K Harness 扩展

诊断链路必须能够回答：

- 本次请求消耗了多少模型、搜索、Token、成本和节点尝试预算。
- 哪个节点发生超时、重试、熔断、降级或 fail closed。
- 当前状态从哪个检查点恢复，哪些节点被安全复用。
- 使用了哪些 Prompt、模型、配置、约束和安全 Policy 版本。
- 本次是 `shadow/enforce/replay` 中哪种模式。

新增事件：

```text
harness.run_started
harness.node_started
harness.node_retried
harness.node_completed
harness.budget_exhausted
harness.circuit_opened
harness.checkpoint_saved
harness.run_resumed
harness.replay_started
harness.release_gate_failed
constraint.compiled
constraint.candidate_rejected
constraint.candidate_unverified
security.input_rejected
security.url_blocked
security.output_rejected
```

`metrics` 只能保存数值和低基数字段；hotel/user/session 等标识必须哈希，错误消息需要脱敏和长度上限。

## 10. Phase K 测试补充

### 10.1 事件完整性

- 每个 `run_id` 恰有一个 run_started 和一个终态事件。
- 每个 NodeOutcome 至少关联一个 node_started 和一个终态事件。
- attempt 单调递增，不能超过 Harness policy。
- checkpoint/resume 事件引用存在的 checkpoint_id。
- shadow 和 replay 事件不会混入 enforce 业务指标。

### 10.2 脱敏与权限

- 测试 API Key、Authorization、Cookie、完整 Prompt 和完整用户输入均不出现在 JSONL、报告、API 和前端。
- 未认证生产请求访问 diagnostics/metrics 返回拒绝。
- 不同 session 不能查询对方 trace。
- 前端公开构建不展示诊断入口。

### 10.3 聚合正确性

- 重试次数、调用预算、成本和耗时聚合与原始 NodeOutcome 一致。
- p95 使用足够样本且空样本返回 null，不伪造 0。
- 降级率区分业务不支持、安全阻断和 Provider 故障。
- release gate 报告能关联失败案例 ID，而不是只有平均数。

计划测试：

```text
tests/unit/test_harness_observability_bridge.py
tests/unit/test_diagnostics_phase_k_aggregation.py
tests/security/test_diagnostics_access.py
tests/security/test_diagnostics_redaction.py
tests/integration/test_phase_k_trace_completeness.py
```

Phase K 门禁：`trace_completeness=100%`、测试秘密泄漏为 0、未授权诊断访问成功为 0。
