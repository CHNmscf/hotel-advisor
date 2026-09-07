# 酒店推荐置信度与决策闭环 DEV_SPEC

> 状态：Implemented（Phase J；线上分桶校准待真实反馈积累）  
> 产品范围：个人项目、C 端推荐、南昌 60–100 家酒店  
> 当前交易边界：仅跳转至 OTA/内容平台，不聚合实时价格、不下单、不支付  
> 依赖：[动态信誉 Spec](./dynamic_hotel_reputation_spec.md)、[视觉评分 V2 Spec](./visual_scoring_v2_spec.md)  
> Phase K 前置：[强约束引擎 Spec](./constraint_policy_engine_spec.md)。强约束资格先于本规格的评分与排序；推荐置信度永远不能覆盖资格失败。

## 1. 目标

本模块回答：“Agent 推荐这家酒店的方向有多可靠？”它不重新评价酒店好坏，也不把模型一句“我很有把握”当作置信度。

系统必须同时产出并展示三个独立结果：

| 指标 | 回答的问题 |
|---|---|
| `hotel_quality_score` | 这家酒店当前客观质量如何？ |
| `personal_match_score` | 它是否适合这次用户需求？ |
| `recommendation_confidence` | 支撑这次推荐的数据和推理是否充分？ |

“高分低置信”表示可能不错但资料不足；“低分高置信”表示证据充分且确实不适合。排序、解释和 UI 都必须保留这种差异。

## 2. 当前业务边界

Phase J 的可上架闭环是：

```mermaid
flowchart LR
    A["用户描述需求"] --> B["意图补全"]
    B --> C["约束编译与能力检查"]
    C --> D["候选与酒店实体匹配"]
    D --> E["读取动态信誉与视觉快照"]
    E --> F["候选资格 Gate"]
    F --> G["质量分 + 个人匹配分"]
    G --> H["推荐置信度与风险闸门"]
    H --> I["Top 10 + 可解释证据"]
    I --> J["跳转 OTA/内容平台"]
    I --> K["记录轻量行为反馈"]
```

本期明确不做：

- 美团、携程、抖音的实时价格、团购、直播、领券聚合。
- 交易、订单、支付、返佣闭环。
- 用户发帖、评论、关注、私信或酒店圈子。
- 用跳转量直接证明酒店质量；跳转只是一种弱行为反馈。

## 3. 推荐分数结构

### 3.1 客观酒店质量

```text
hotel_quality_score
= 0.75 * dynamic_reputation_score
 + 0.25 * visual_quality_score

quality_confidence
= 0.75 * reputation_confidence
 + 0.25 * visual_confidence
```

缺失视觉分时，`hotel_quality_score` 只使用动态信誉分并重新归一化；`visual_confidence` 按 0 计入 `quality_confidence`，因此公开质量结论的可信程度会下降。不得用默认 50 补齐。权重配置化，且公开质量分不使用用户偏好和商业跳转收益。

### 3.2 个人匹配分

`personal_match_score` 由当前查询约束和已确认偏好组成，首版包含：

| 因子 | 默认权重 | 说明 |
|---|---:|---|
| 地点/距离匹配 | 0.30 | 城市、商圈、地标和可接受距离 |
| 出行场景匹配 | 0.25 | 商务、亲子、情侣、休闲、预算型 |
| 显式要求匹配 | 0.25 | 安静、停车、早餐、房型等可验证条件 |
| 视觉偏好匹配 | 0.20 | 有明确风格偏好时使用 |

没有视觉偏好时重新归一化其他因子。未经当前用户确认的推断偏好不能作为强筛选条件。价格因当前阶段不可靠，不进入首版匹配分；用户预算只能用于有可信参考价的数据，否则显示“价格需前往平台确认”。

### 3.3 原始推荐分

```text
raw_recommendation_score
= 0.60 * hotel_quality_score
 + 0.40 * personal_match_score
```

风险闸门可做封顶而非隐式扣分：例如存在 `critical_recent_issue` 时，最高只能进入“谨慎考虑”，并在结果中说明原因。

## 4. 推荐置信度

### 4.1 组成

```text
recommendation_confidence
= 0.25 * review_evidence_coverage
 + 0.20 * recency_coverage
 + 0.15 * cross_source_consistency
 + 0.15 * visual_completeness
 + 0.10 * intent_completeness
 + 0.10 * hotel_identity_confidence
 + 0.05 * agent_execution_completeness
```

说明：

- `review_evidence_coverage`：核心维度证据数量和覆盖情况。
- `recency_coverage`：是否有足够近期评价与图片，而不是数据采集是否刚发生。
- `cross_source_consistency`：独立来源是否相互印证；高度冲突会降置信度，但冲突本身需展示。
- `visual_completeness`：有效图片数、场景覆盖和来源多样性。
- `intent_completeness`：地点、场景和关键要求是否明确；预算不是本期强制项。
- `hotel_identity_confidence`：搜索结果、评论和图片是否确属同一酒店。
- `agent_execution_completeness`：依赖模块是否成功返回、是否发生降级或超时。

推荐置信度是规则与数据计算结果，不接受 LLM 自报值。初始版本是“可靠度指数”，只有经过真实反馈校准后才能把它称为概率。

### 4.2 置信度等级

| 等级 | 范围 | 展示与排序策略 |
|---|---:|---|
| high | `>=0.75` | 可进入主推荐，展示“资料较充分” |
| medium | `0.50–0.74` | 正常展示，并提示主要缺口 |
| low | `<0.50` | 可作为探索候选，不做强结论 |

### 4.3 不确定性收缩

为防止低置信度极端分支配排序，计算展示用稳健分：

```text
confidence_adjusted_score
= 50 + recommendation_confidence * (raw_recommendation_score - 50)
```

该公式不会把低置信酒店判为差，只会把它向中性收缩。结果页必须同时返回原始推荐分和置信度，不能只暴露调整后分数。

### 4.4 四象限解释

| 推荐分 | 置信度 | 产品含义 |
|---|---|---|
| 高 | 高 | 主推荐：适合且证据充分 |
| 高 | 低 | 探索推荐：可能适合，但资料少 |
| 低 | 高 | 明确不匹配：证据充分但不符合需求 |
| 低 | 低 | 暂不下结论：不进入主要结果 |

## 5. 排序与探索策略

Top 10 默认组成：

- 8 个按 `confidence_adjusted_score` 排序的主候选。
- 1 个新酒店探索位：质量分不低于 60、置信度低但无严重风险。
- 1 个改善中酒店探索位：`trend=improving`、证据满足恢复条件且无当前严重风险。

若没有合格探索候选，名额回流主排序。探索位必须标记原因，不能伪装成最高确定性结果。此策略防止历史热门酒店永久占满推荐，也给新酒店和真实改善酒店合理曝光机会。

硬性规则：

- `critical_recent_issue` 酒店不得进入前 3，除非用户明确要求查看并收到风险说明。
- 酒店身份可信度低于 0.6 不进入 Top 10。
- 只因 OTA 跳转链接较多不能加推荐分。
- 任何缺失因子都通过重新归一化和降低置信度处理，不能填伪分。

### 5.1 Phase K 候选资格前置

Phase K 将用户强约束、排除条件和系统政策统一为 `EligibilityDecision`：

```text
eligible   → 可以进入本规格的评分和主排序
ineligible → 不计算主推荐排名
unverified → 不进入严格主推荐；只可在独立“资料待确认”区域展示
```

不变量：

- `hotel_quality_score` 再高也不能挽救 `ineligible`。
- `recommendation_confidence` 再高也不能把 `violated/unknown` 改为 `satisfied`。
- 软偏好只进入 `personal_match_score`，不能改变 eligibility。
- 用户要求依赖当前未支持能力（如实时价格）时，结果必须显示 capability gap，不能用推荐分近似满足。
- Phase J 已有身份阈值和严重风险排名闸门迁移到统一 Policy Engine 时必须双写比较，旧行为未证明一致前不得删除。

## 6. `RecommendationDecision` 数据模型

每一次呈现给用户的酒店推荐都保存一条决策记录：

| 字段 | 说明 |
|---|---|
| `decision_id/session_id/request_id/user_id_hash` | 决策与会话追踪；用户标识最小化 |
| `hotel_uid/rank/slot_type` | 酒店、名次与 `main/new_exploration/improving_exploration` |
| `hotel_quality_score/quality_confidence/personal_match_score` | 客观质量、质量可信程度与个性化分 |
| `raw_recommendation_score/confidence_adjusted_score` | 调整前后推荐分 |
| `recommendation_confidence/confidence_level` | 可靠度 |
| `confidence_components` | 七项子置信度 |
| `matched_factors/unmatched_factors` | 推荐与不匹配原因 |
| `evidence_ids/quality_snapshot_id/visual_assessment_id` | 证据链 |
| `risk_flags/degradation_reasons` | 风险与模块降级 |
| `eligibility/constraint_results/unverified_constraints` | Phase K 候选资格、三值约束结果与未知项 |
| `constraint_policy_version` | 强约束与系统政策版本 |
| `formula_version/model_versions/prompt_versions` | 重放版本 |
| `created_at` | 决策时间 |

推荐报告生成模型只能基于该结构化对象写解释，不能自行改变分数、消除风险或创造未出现的理由。

## 7. OTA 外部跳转

酒店详情只维护可验证的平台落地链接：

```json
{
  "platform": "ctrip",
  "url": "https://example.com/hotel/123",
  "link_type": "hotel_detail",
  "verified_at": "2026-08-18T00:00:00+08:00",
  "status": "active"
}
```

规则：

- 按平台名展示“前往携程/美团/抖音查看”，不展示无法验证的实时最低价。
- 跳转前提示“价格、房态、券和套餐以目标平台为准”。
- 失效链接每日检查；连续失败后隐藏，不能跳到搜索首页冒充酒店详情页。
- 跳转事件可用于评估推荐是否有吸引力，但不得反向变成商家质量分。

## 8. 轻量反馈闭环

Phase J 不做社区，但需要记录匿名、最小化的产品行为事件：

| 事件 | 含义 | 强度 |
|---|---|---|
| `recommendation_impression` | 结果被展示 | 极弱 |
| `hotel_detail_open` | 查看详情 | 弱正向 |
| `compare_add` | 历史实验事件；当前 UI 不产生 | 中等正向，仅兼容旧记录 |
| `outbound_click` | 跳转平台 | 中等正向，不代表预订 |
| `recommendation_helpful` | 用户明确有帮助 | 强正向 |
| `not_interested` | 用户明确不感兴趣 | 强负向，仅影响个性化 |
| `information_incorrect` | 用户报告信息错误 | 触发审核，不直接改分 |

反馈用于三件事：评估排序、校准置信度、改进个人匹配。它不直接修改客观酒店质量分；客观质量变化必须回到证据管道和动态信誉快照。

## 9. API 与 UI

`POST /api/recommendations` 的每个结果至少返回：

```json
{
  "hotel_uid": "hotel_nc_001",
  "rank": 1,
  "slot_type": "main",
  "hotel_quality_score": 81.0,
  "quality_confidence": 0.76,
  "personal_match_score": 88.0,
  "raw_recommendation_score": 83.8,
  "recommendation_confidence": 0.79,
  "confidence_level": "high",
  "trend": "improving",
  "matched_factors": ["距八一广场近", "现代风格匹配"],
  "risk_flags": [],
  "data_gaps": ["缺少近期早餐证据"],
  "outbound_links": [{"platform": "ctrip", "url": "..."}],
  "decision_id": "rd_01"
}
```

结果卡建议展示顺序：推荐理由 → 个人匹配分 → 酒店质量分与趋势 → 置信度与资料缺口 → 正负证据 → 外部跳转。不要只显示一个“综合 92 分”。

## 10. 校准、监控与实验

初期用人工标注集检查置信度排序：高置信结果的证据完整率、事实错误率必须明显优于低置信结果。积累显式反馈后使用 Brier Score、ECE 和分桶准确率做校准；在完成校准前 UI 使用“高/中/低资料可信程度”，不宣称“79% 推荐正确率”。

关键指标：`decision_traceability_coverage`、`high_confidence_error_rate`、`confidence_distribution`、`outbound_click_rate_by_bucket`、`helpful_rate_by_bucket`、`exploration_slot_ctr`、`identity_mismatch_rate`、`agent_degradation_rate`。

实验必须固定公式版本，并记录分流，不允许同时改变候选集、权重和 UI 后只归因于置信度算法。

## 11. 测试与验收

### 11.1 必测场景

1. 高质量、高匹配、多来源且图片齐全：高分高置信，进入主推荐。
2. 新酒店少量优质资料：高潜力低置信，进入探索位而非榜首。
3. 酒店客观质量高但不符合用户“安静”要求：质量高、匹配低。
4. 酒店分数高但图片过旧、评论来源单一：推荐置信度下降并显示缺口。
5. 某 Agent 超时：记录降级原因，重新归一化可用因子并降低置信度。
6. 无可靠价格：不展示最低价，不因缺价判为低质量。
7. 严重近期卫生风险：触发排名闸门，理由和证据可追溯。

### 11.2 Phase J 验收标准

- Top 10 每条结果都有 `RecommendationDecision`，证据链覆盖率 100%。
- 客观质量分、个人匹配分、推荐置信度在类型、公式、API 和 UI 中完全分离。
- 无图、无价格、模块超时不会静默填 50 分。
- 新酒店和改善酒店探索位可配置、可关闭、可解释。
- OTA 链接可跳转且展示平台数据免责声明；系统不声称已获取实时价格。
- 高置信度结果在人工评审集中的事实错误率低于中/低置信度分桶。
- 所有推荐可用决策记录、快照 ID 和版本号离线重放。

### 11.3 Phase K 约束前置回归

新增必测不变量：

1. 同一酒店质量分从 20 提升到 95，若违反强约束，仍不得进入主推荐。
2. 同一酒店推荐置信度从 0.3 提升到 0.9，若强约束未知，仍不得显示为已满足。
3. 只改变软偏好，不得改变候选 `eligible/ineligible`，只能改变个人匹配与排序。
4. 用户画像中的偏好不得直接淘汰候选；本轮明确排除可以淘汰。
5. `live_price_unavailable` 时，任何推荐解释不得声称“符合 300 元以内”。
6. `unverified` 候选只能进入独立展示位，不能占用主推荐或改善/新酒店探索位。
7. Constraint Gate 超时或 policy 损坏必须 fail closed，不能绕过后继续评分。
8. 推荐报告模型删除风险、未知约束或改变 eligibility 时，Output Guard 必须拒绝其自由文本。

计划测试文件：

```text
tests/integration/test_constraint_decision_chain.py
tests/property/test_decision_never_overrides_constraints.py
tests/golden/test_phase_k_recommendation_eligibility.py
tests/replay/test_phase_k_decision_replay.py
```

Phase K 发布增加零容忍门禁：`hard_constraint_violation_rate=0`、`false_satisfied_rate=0`、`constraint_traceability_coverage=100%`。
