# 可观测性与诊断面板规格文档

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
  "component": "api|agent|rag|llm|test",
  "operation": "string",
  "status": "ok|degraded|error",
  "duration_ms": 0,
  "summary": "string",
  "error_type": "string|null",
  "error_message": "string|null",
  "fallback_reason": "string|null",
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
