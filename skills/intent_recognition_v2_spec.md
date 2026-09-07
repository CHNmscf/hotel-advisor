# 意图识别 V2 优化规格文档（Phase J 兼容基线）

> 版本：1.1（2026-08-18 Phase J 业务边界优化）
> 范围：意图识别、日期归一化、多轮意图合并、推荐/外部跳转分发；保留价格查询兼容规则
> 约束：本规格为增量改造，不修改无关的既有酒店推荐功能。

> **当前默认运行档位**：`phase_j_outbound_only`。只要地点明确即可进入完整推荐；入住/离店日期是可选增强条件，不再为了已关闭的实时比价阻塞用户或自动伪造日期。旧 Price Agent 规则归入 `legacy_price_experiment`，仅在 `release_scope.price_aggregation=true` 时启用。

> **Phase K 演进说明**：V2 已实现并继续承担日期解析、规则优先和旧 `ParsedIntent` 兼容；增量操作、请求类型、字段级来源/置信度、强弱语义和受限指代由 [意图识别 V3 Spec](./intent_recognition_v3_spec.md) 定义。Phase K `enforce` 后若两者冲突，以 V3 和 [可靠性总 Spec](./reliability_architecture_spec.md) 为准。

## 1. 背景

当前意图识别主链路主要依赖 LLM 输出 JSON：

```text
用户输入 -> Prompt -> LLM -> JSON 解析 -> ParsedIntent -> Graph 路由
```

这个机制已经能跑通基础流程，但在真实酒店搜索场景里暴露出几个问题：

- “今天”“明天”“这周末”等相对日期缺少当前日期上下文，容易被 LLM 猜错。
- 多轮追问时，用户补充“今天”“住一晚”“南昌”等短回答后，旧的地点、预算、日期可能丢失。
- 没有完整入住/离店日期时，价格模块仍可能被调用。
- 钟点房、休息房、日租房、券包价格可能混入住宿价格。
- 简单明确的输入仍然每次调用 LLM，慢且不稳定。
- LLM 返回非标准 JSON 时，缺少稳定的兜底和日志分类。

V2 目标链路为：

```text
用户输入
-> 读取会话状态和历史意图
-> 注入当前日期/时区上下文
-> 规则快速匹配
-> 未命中规则再调用 LLM
-> JSON/Schema 校验
-> 合并历史 intent
-> 判断核心字段完整性
-> 针对性追问或分发业务模块
```

## 2. 目标

1. 常见中文日期表达必须稳定解析为绝对日期。
2. 多轮澄清时保留用户已提供的地点、预算、日期等约束。
3. Phase J 只要地点明确即可推荐；没有完整住宿日期范围时仍不允许查询价格。
4. 候选酒店搜索阶段不再抽取或写入价格。
5. 钟点房、小时房、休息房、日租房、券类价格不得进入评分和展示。
6. 简单高置信输入优先走规则，减少 LLM 调用。
7. LLM JSON 失败时可观测、可降级、不可继续误分发。

## 3. 非目标

- 不实现下单、支付或 OTA 交易闭环。
- 不改造 Phase H 证据库离线管道。
- 不重设计完整 LangGraph 拓扑。
- 不引入新的第三方日期解析库。
- 不依赖、不查看、不修改 `INTENT_OPTIMIZATION_SPEC.md`。

## 4. 需要改动的文件

| 文件 | 操作 | 说明 |
|---|---|---|
| `src/core/types.py` | 修改 | 扩展 `ParsedIntent`，新增完整性判断辅助属性 |
| `src/skills/date_resolver.py` | 新增 | 基于 Asia/Shanghai 当前日期解析相对日期 |
| `src/skills/intent_rules.py` | 新增 | 规则优先的意图和槽位抽取 |
| `src/skills/extract_hotel_info.py` | 修改 | 统一编排规则、LLM 兜底、校验、追问 |
| `config/prompts/intent_parsing.txt` | 修改 | 注入日期上下文和更严格 JSON 输出协议 |
| `src/agents/coordinator.py` | 修改 | 稳定合并历史 intent 和新解析结果 |
| `src/api/routes/search.py` | 修改 | clarify/stream 流程保留 `prev_intent` 与会话状态 |
| `src/agents/price_agent.py` | 修改 | 日期范围不完整时跳过价格查询 |
| `src/skills/fetch_platform_prices.py` | 修改 | 要求日期范围并过滤无效价格类型 |
| `src/skills/search_hotels_online.py` | 修改 | 候选搜索阶段不再抽取或写入 `prices` |
| `tests/unit/test_date_resolver.py` | 新增 | 日期解析单元测试 |
| `tests/unit/test_intent_rules.py` | 新增 | 规则解析单元测试 |
| `tests/unit/test_extract_hotel_info.py` | 修改 | 按 V2 核心字段要求更新旧测试 |
| `tests/integration/test_intent_clarify_v2.py` | 新增 | 多轮追问集成回归测试 |

## 5. ParsedIntent V2

在现有 `ParsedIntent` 基础上扩展以下字段：

```python
class ParsedIntent(BaseModel):
    location: Optional[str] = None
    check_in: Optional[str] = None
    check_out: Optional[str] = None
    nights: Optional[int] = None
    budget_min: Optional[float] = None
    budget_max: Optional[float] = None
    guests: Optional[int] = None
    room_count: Optional[int] = None
    style_preference: Optional[str] = None
    scenario: TravelScenario = TravelScenario.UNKNOWN
    extra_requirements: list[str] = Field(default_factory=list)
    exclude_hourly_room: bool = True
    price_mode: str = "overnight_only"
    intent_kind: str = "hotel_search"
    parse_source: str = "unknown"
    date_source: str = "unknown"
```

### 5.1 完整性分层

V2 必须按发布档位区分推荐完整性。当前默认档位：

```text
can_search_candidates = location 存在
can_run_full_recommendation = location 存在
can_prepare_dated_outbound_link = location + check_in + (check_out 或 nights)
can_fetch_prices = false  # release_scope.price_aggregation=false
```

Phase J 中 `ParsedIntent.is_complete` 表示完整推荐条件：

```text
location 存在
```

旧实验档位 `legacy_price_experiment` 仍保留原条件：

```text
can_run_full_recommendation = location + check_in + (check_out 或 nights)
can_fetch_prices = release_scope.price_aggregation
                   and location + check_in + check_out
```

如果存在 `nights` 但没有 `check_out`，系统必须推导：

```text
check_out = check_in + nights
```

### 5.2 默认值

默认值只能在核心字段完整后填充：

| 字段 | 默认值 |
|---|---|
| `guests` | `2` |
| `room_count` | `1` |
| `exclude_hourly_room` | `true` |
| `price_mode` | `overnight_only` |
| `budget_min/budget_max` | 不默认 |
| `check_in` | 默认不填；Phase J 不为完成推荐而自动伪造日期 |
| `check_out` | 只能由用户明确给出或由 `check_in + nights` 推导；Phase J 不自动补今天/明天 |

## 6. 日期解析器

新增文件：

```text
src/skills/date_resolver.py
```

### 6.1 职责

- 使用 Asia/Shanghai 当前日期作为参考日期。
- 将常见相对日期表达转换为 ISO 日期。
- 支持由 `check_in + nights` 推导 `check_out`。
- 为 LLM fallback 提供当前日期上下文。
- 只使用 Python 标准库。

### 6.2 支持表达

假设当前日期为 `2026-05-27`：

| 输入 | 期望 |
|---|---|
| `今天` | `2026-05-27` |
| `明天` | `2026-05-28` |
| `后天` | `2026-05-29` |
| `周五` / `本周五` | 本周未过去的周五 |
| `下周五` | 下周五 |
| `这周末` / `本周末` | 最近的周六 |
| `下周末` | 下周六 |
| `5月30日` | `2026-05-30` |
| `6.1` | `2026-06-01` |
| `6月1日到6月3日` | 入住 `2026-06-01`，离店 `2026-06-03` |
| `住一晚` | `nights=1` |
| `住两晚` | `nights=2` |

如果解析出的月日已经早于当前日期，则自动滚动到下一年。

### 6.3 日期上下文

日期解析器需要提供如下文本给 LLM Prompt：

```text
当前日期：2026-05-27
当前时区：Asia/Shanghai
今天=2026-05-27
明天=2026-05-28
后天=2026-05-29
本周末=2026-05-30
下周末=2026-06-06
```

## 7. 规则引擎

新增文件：

```text
src/skills/intent_rules.py
```

### 7.1 规则优先处理的输入

规则层应优先处理高置信输入：

```text
南昌200元酒店
南昌今天住一晚
南昌八一广场附近明天300以内
今天
明天住两晚
住一晚
便宜点
不限预算
不要早餐
要含早
```

### 7.2 槽位抽取规则

| 槽位 | 规则 |
|---|---|
| `location` | 城市词典 + 常见区域/地标后缀 |
| `check_in` | 日期解析器 |
| `check_out` | 日期范围或由 `nights` 推导 |
| `nights` | `住一晚/住两晚/住3晚` |
| `budget_max` | `200元`、`200以内`、`不超过300`、`300以下` |
| `budget_min/budget_max` | `200到400`、`200-400`、`200~400` |
| `scenario` | `出差 -> business`、`亲子/带孩子 -> family`、`情侣/约会 -> couple`、`便宜/性价比 -> budget` |
| `extra_requirements` | `含早`、`近地铁`、`免费停车`、`江景`、`安静` |

### 7.3 追问短回答规则

如果用户输入本身没有地点，但明显是追问回答，规则层可以返回部分 intent：

```text
今天 -> 只填 check_in
住一晚 -> 只填 nights
南昌 -> 只填 location
不限预算 -> 清空预算
```

这些部分 intent 必须先与历史 intent 合并，再判断完整性。

### 7.4 解析来源

规则生成的结果：

```text
parse_source = "rule"
```

LLM 生成的结果：

```text
parse_source = "llm"
```

合并后的结果：

```text
parse_source = "merged"
```

## 8. LLM 兜底

LLM 只负责复杂、模糊或规则无法高置信解析的表达。

### 8.1 Prompt 要求

`config/prompts/intent_parsing.txt` 必须包含：

- 当前日期上下文
- 输出 JSON Schema
- 合法枚举值
- 不允许凭空补地点或日期
- 日期、缺字段、多轮补充相关示例

Prompt 需要支持这些占位符：

```text
{date_context}
{previous_intent}
{user_input}
```

### 8.2 JSON 输出协议

LLM 必须只输出 JSON：

```json
{
  "location": null,
  "check_in": null,
  "check_out": null,
  "nights": null,
  "budget_min": null,
  "budget_max": null,
  "guests": null,
  "room_count": null,
  "style_preference": null,
  "scenario": "unknown",
  "extra_requirements": [],
  "exclude_hourly_room": true,
  "price_mode": "overnight_only",
  "intent_kind": "hotel_search",
  "parse_source": "llm",
  "date_source": "unknown",
  "needs_clarification": false,
  "missing_fields": [],
  "clarify_question": null
}
```

### 8.3 P0 校验

JSON 解析成功后必须校验：

- 日期字段必须是 `YYYY-MM-DD`
- `check_out` 必须晚于 `check_in`
- `nights` 必须为正数
- 预算必须非负
- `scenario` 必须是合法 `TravelScenario`
- `extra_requirements` 必须是数组

非法字段应丢弃，不可信任。

### 8.4 JSON 失败处理

LLM JSON 解析失败时：

1. 先去除 markdown 代码块重试。
2. 再尝试提取正文中的第一个 JSON 对象。
3. 仍失败则返回开放式澄清：

```text
抱歉，我没能理解您的酒店需求。请先告诉我想住的城市、区域或地标；日期可以稍后补充。
```

JSON 失败时不得继续分发到搜索或价格模块。

## 9. 多轮合并策略

合并发生在规则/LLM 解析之后、完整性判断之前。

### 9.1 默认合并

```text
新输入中的非空字段覆盖历史字段
新输入为空的字段沿用历史字段
extra_requirements 合并并去重
```

### 9.2 明确替换

| 表达 | 行为 |
|---|---|
| `换成杭州`、`改成杭州`、`去杭州` | 覆盖 `location` |
| `改成明天`、`换到周五` | 覆盖 `check_in`，如果已有 `nights` 则重算 `check_out` |
| `住两晚` | 覆盖 `nights`，并重算 `check_out` |
| `预算300`、`300以内` | 覆盖 `budget_max` |

### 9.3 清空字段

| 表达 | 行为 |
|---|---|
| `不限预算`、`预算不限`、`不管价格` | 清空 `budget_min` 和 `budget_max` |
| `不要早餐`、`不需要含早` | 移除早餐要求 |
| `不要近地铁` | 移除近地铁要求 |

### 9.4 日期重算

如果 `check_in` 变化且已有 `nights`：

```text
check_out = new_check_in + nights
```

如果 `nights` 变化且已有 `check_in`：

```text
check_out = check_in + new_nights
```

## 10. 追问策略

追问必须精准、按优先级进行。

### 10.1 缺失字段优先级

1. `location`
2. 用户明确要求日期相关筛选或带日期跳转时，补 `check_in`
3. 已有 `check_in` 且需要完整日期时，补 `check_out` 或 `nights`

Phase J 中只有 `location` 是推荐阻塞字段；日期追问是可选增强，不得阻塞首屏推荐。

### 10.2 追问话术

| 缺失字段 | 追问 |
|---|---|
| `location` | `请问您打算在哪个城市或区域入住？` |
| `check_in` | `请问您计划哪天入住？` |
| `check_out/nights` | `请问您住几晚，或哪天离店？` |
| JSON 解析失败 | `抱歉，我没能理解您的酒店需求。请先告诉我想住的城市、区域或地标；日期可以稍后补充。` |

### 10.3 示例

```text
用户：南昌200元酒店
系统：直接进入搜索和推荐流程；结果提示实时价格需前往平台确认，并可选询问入住日期以生成更准确的外部跳转
```

### 10.4 追问上限

连续追问不超过 2 轮。

- 如果仍缺失 `location`，无法生成候选，继续开放式澄清城市或区域。
- 如果已有 `location`，Phase J 直接推荐，不因缺日期继续强制追问，也不默认今天入住、明天离店。
- 只有启用 `legacy_price_experiment` 时才可沿用“追问最多 2 轮后临时默认日期”的旧降级；该日期不得写入长期偏好，响应必须明确提示。

## 11. 业务分发前置条件

### 11.1 候选搜索

候选搜索只要求：

```text
location 存在
```

Phase J 正常对话主流程在地点明确后直接进入完整推荐；日期只用于用户主动提供的行程约束或构造支持日期参数的平台链接。

### 11.2 价格模块

Phase J 默认 `release_scope.price_aggregation=false`：不分发 Price Agent，`GET /api/hotels/{id}/prices` 返回 `feature_disabled`，前端不渲染价格比较。以下规则仅供 `legacy_price_experiment` 启用时兼容。

价格查询只允许在以下条件满足时执行：

```text
check_in 和 check_out 均存在
```

如果日期范围不完整：

- 不调用 `FetchPlatformPrices`
- 不给酒店写入价格
- 不展示伪实时价格
- 价格评分必须标记为无价格数据或使用明确降级分

`GET /api/hotels/{id}/prices` 的日期解析优先级：

1. 显式 query 参数 `check_in/check_out`
2. 当前 session 的 `latest_intent.check_in/check_out`
3. 仍缺失时返回 `price_status=requires_dates`，不查价、不写价

当日期来自追问上限默认值时，允许查价，但响应必须保留 `date_source=system_default_after_clarify_limit`。

### 11.3 候选搜索不得写入价格

`SearchHotelsOnline` 只能提取：

```text
name
address
city
brand
star
rating
image_urls
tags
```

不得提取或赋值：

```text
prices
```

搜索失败或无候选时不得构造 demo/mock 酒店、价格或评分；接口应返回空列表和可解释提示。

### 11.4 前端默认日期标识

当后端返回 `date_source=system_default_after_clarify_limit` 时，前端必须在搜索结果页、聊天结果和酒店详情价格区展示醒目标识：

```text
你暂未提供入住日期，系统已按当前日期为你查询价格。
当前使用 {check_in} 入住、{check_out} 离店；价格仅供该日期参考，可修改日期重新查询。
```

该提示必须来自结构化字段 `check_in/check_out/date_source`，不得依赖解析普通中文 message。

### 11.4 评分归一化

候选搜索得到的评分必须归一化：

```text
0-5 分制：保持不变
5-10 分制：除以 2
10-100 分制：除以 20
非法值：丢弃
```

这用于避免 `rating=9.5` 触发 `Hotel.rating <= 5` 校验失败。

## 12. 价格过滤规则

`FetchPlatformPrices` 创建 `HotelPrice` 前必须过滤无效价格。

### 12.1 排除词

只要 `room_type`、标题、摘要或套餐文本中出现以下词，必须跳过：

```text
钟点房
小时房
休息房
午休房
日租房
4小时
3小时
2小时
代金券
优惠券
团购券
套餐券
餐饮券
温泉券
```

### 12.2 无效价格

以下情况必须跳过：

- `price` 缺失或为 null
- `price <= 0`
- 明显不是每晚过夜住宿价格
- 无法判断是否为过夜住宿价格

### 12.3 未来可扩展字段

后续可以给 `HotelPrice` 增加：

```text
check_in
check_out
price_mode
is_overnight
```

V2 第一版可以先只做过滤，不强制改 `HotelPrice` 数据结构。

## 13. 前端展示规则

前端不应该在没有真实过夜价格时展示 `min_price`。

V2 优先由后端保证：没有完整日期就不写入价格。前端后续可加防御文案：

```text
未提供入住/离店日期，暂不展示实时价格
```

## 14. 日志与可观测性

需要增加结构化日志：

```text
intent.rule_hit
intent.llm_fallback
intent.json_parse_failed
intent.merge
intent.missing_fields
intent.dispatch_blocked
price.skipped_missing_dates
price.filtered_non_overnight
```

日志不得记录 API Key、API Key 前缀、长度或掩码片段，也不得记录超长完整 Prompt。

## 15. 测试计划

### 15.1 日期解析单测

假设当前日期为 `2026-05-27`，时区 `Asia/Shanghai`。

| 输入 | 期望 |
|---|---|
| `今天入住` | `check_in=2026-05-27` |
| `明天入住` | `check_in=2026-05-28` |
| `后天住一晚` | `check_in=2026-05-29`，`nights=1`，`check_out=2026-05-30` |
| `下周五` | 解析为下周五 |
| `6月1日到6月3日` | `check_in=2026-06-01`，`check_out=2026-06-03` |

### 15.2 规则解析单测

| 输入 | 期望 |
|---|---|
| `南昌200元酒店` | 解析 location + budget，缺日期 |
| `南昌今天住一晚200以内` | 完整 intent，来源为 rule |
| `今天` + 历史 intent | 补充 `check_in` |
| `住一晚` + 历史 intent | 补充 `nights/check_out` |
| `不限预算` | 清空预算 |
| `不要含早` | 移除早餐要求 |

### 15.3 意图解析单测

| 场景 | 期望 |
|---|---|
| 规则完整命中 | 不调用 LLM |
| 规则部分命中 | 合并历史后精准追问 |
| LLM 返回合法 JSON | 解析并校验 |
| LLM 返回非法 JSON | 开放式澄清 |
| LLM 返回 markdown JSON | 可成功解析 |
| LLM 返回非法日期 | 丢弃非法日期并追问 |

### 15.4 集成测试

| 对话 | 期望 |
|---|---|
| `南昌200元酒店` | 地点已完整，直接返回推荐；预算仅作已知线索，提示外部核价 |
| `今天` + 历史 intent | 保留 location=南昌、budget_max=200，补充 `check_in` 并刷新推荐 |
| `住一晚` + 历史 intent | 补齐 `nights/check_out` 并刷新推荐，不调用已关闭的 Price Agent |
| `南昌今天住一晚200以内` | 直接进入搜索 |
| `南昌今天酒店` | 直接进入搜索；不强制追问住几晚 |
| `南昌今天住一晚` 后 `换成杭州` | location 变为杭州，日期保留 |
| `南昌今天住一晚300以内` 后 `不限预算` | 预算被清空 |
| 已有 location 但无日期 | 直接推荐；`check_in/check_out` 保持 null，不伪造默认日期 |

## 16. 实施顺序

1. 扩展 `ParsedIntent` 和辅助完整性判断。
2. 新增 `date_resolver.py` 和单元测试。
3. 新增 `intent_rules.py` 和单元测试。
4. 更新 `intent_parsing.txt`。
5. 重构 `extract_hotel_info.py`。
6. 更新 `coordinator.py` 的合并逻辑。
7. 更新 `/api/search/clarify` 和 stream 流程的状态保留。
8. 默认关闭 Price Agent 分发；在 `legacy_price_experiment` 中保留日期不完整跳过逻辑。
9. 从 `search_hotels_online.py` 移除价格抽取。
10. 保留 `fetch_platform_prices.py` 无效价格过滤，只有显式启用旧实验档位才运行。
11. 更新旧测试并新增 V2 集成测试。
12. 运行目标单测和集成测试。

## 17. 验收标准

V2 完成后必须满足：

- `南昌200元酒店` 在地点明确后直接返回推荐，不强制追问日期。
- 后续回答 `今天`，系统保留 `location=南昌` 和 `budget_max=200`，补充日期并刷新推荐。
- 再回答 `住一晚`，系统能推导离店日期，但 Phase J 不调用 Price Agent。
- `南昌今天住一晚200以内` 可通过规则完整解析。
- 候选搜索阶段不再写入 `prices`。
- Phase J 不分发价格模块，`/api/hotels/{id}/prices` 返回 `feature_disabled`。
- 已有地点但无日期时保持日期为空，不默认今天/明天，也不阻塞推荐。
- 仅在 `legacy_price_experiment` 中，日期范围不完整时价格模块返回 `requires_dates`。
- 钟点房、小时房、券类价格不会出现在 `Hotel.prices`。
- `rating=9.2` 会归一化为 `4.6`。
- LLM 返回非法 JSON 时不会进入搜索。
- 新增测试覆盖日期解析、规则抽取、多轮合并和价格前置拦截。

## 18. Phase K 兼容与退役边界

V2 在 Phase K 不直接删除，采用双轨迁移：

```text
同一输入
├─ V2 → ParsedIntent（现网基线）
└─ V3 → IntentDelta + EffectiveIntentV3（shadow）
```

必须记录语义差异而不是只比较 JSON：

- 最终地点、日期和预算是否一致。
- V3 是否正确识别撤销、替换、排除和请求类型。
- V2 的历史字段是否被 V3 合法保留或明确清空。
- V3 是否产生了 V2 无法表达的强约束/未知能力。
- 两条链最终是否触发不同业务路由。

迁移门禁：

1. V2 所有日期、地点完整性和 Phase J 价格关闭测试必须 100% 回归通过。
2. V3 影子模式不得改变用户结果或产生外部副作用。
3. V2/V3 的关键字段差异必须达到人工标注集要求，不能以 LLM 自报置信度通过。
4. 切换 `enforce` 后，V2 只作为旧接口适配器，不能再次覆盖 V3 已执行的 `UNSET/REMOVE/REPLACE`。
5. 画像字段进入 V3 时默认是软偏好；只有当前用户明确确认才能成为强约束。

新增兼容测试：

```text
tests/contract/test_intent_v2_v3_compatibility.py
tests/integration/test_intent_v3_shadow_mode.py
tests/golden/test_intent_v2_regression.py
```
