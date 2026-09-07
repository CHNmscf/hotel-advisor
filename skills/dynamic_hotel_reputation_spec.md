# 酒店动态信誉与可恢复评分 DEV_SPEC

> 状态：Implemented（Phase J；真实南昌数据运行验收待执行）  
> 适用范围：南昌首批 60–100 家酒店  
> 依赖：[评价证据管道 Spec](./deep-research-report.md)  
> 不替代：`confidence`、`review_confidence` 等证据质量字段

## 1. 目标与产品决策

本模块解决“酒店曾经有卫生、服务或设施问题，改善后是否还能恢复推荐度”的问题。系统不能因为一批历史差评永久判死一家酒店，也不能因为几条集中好评就立刻洗掉严重问题。

核心决策如下：

1. 历史问题永久保留在审计记录中，但对当前评分的影响随时间衰减。
2. 卫生、噪音、设施等可改善维度按“事件发生时间”计算新旧，不以采集时间冒充评论时间。
3. 严重负面可以快速降低评分；恢复必须由近期、多来源、连续证据证明，速度慢于下降速度。
4. 数据少表示“低置信度”，不等于“低质量”。新酒店使用贝叶斯先验，不直接排到末尾。
5. 公开酒店质量分与个人推荐分分离。本 Spec 只产出客观、可审计的动态信誉分、维度分和趋势。

### 1.1 不在本期范围

- 不接受酒店商家付费改分、人工删差评或自行声明“已整改”后直接加分。
- 不建设商家后台、申诉系统或社区评论发布系统。
- 不聚合 OTA 实时价格，不参与下单和支付。
- 不把 LLM 的主观自报置信度直接作为分数。

## 2. 评分对象与术语

| 对象 | 范围 | 含义 |
|---|---:|---|
| `DimensionScore` | 0–100 | 卫生、服务、设施、噪音等单一维度的当前客观分 |
| `ReputationScore` | 0–100 | 评价证据多个客观维度汇总后的动态信誉分 |
| `dimension_confidence` | 0–1 | 单维度证据是否充分、近期且来源多样 |
| `reputation_confidence` | 0–1 | 动态信誉分整体可信程度 |
| `trend` | enum | `improving/stable/deteriorating/uncertain` |
| `historical_issue` | object | 仍保留、但影响可能已衰减的历史问题 |
| `recovery_event` | object | 满足恢复条件后形成的可审计改善事件 |

`ReputationScore` 不是 OTA 星级、平台评分或个性化推荐分；`reputation_confidence` 也不是信誉分。最终公开 `HotelQualityScore` 由推荐决策层组合动态信誉与客观视觉质量，接口、数据库和 UI 不得混用这些概念。

## 3. 输入数据契约

动态评分消费 `EvidenceCard`，除旧字段外依赖以下时间与强度字段：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `event_time` | datetime | 否 | 评论所描述事件的时间；未知时为空 |
| `event_time_precision` | enum | 是 | `exact/day/month/quarter/range/unknown` |
| `time_confidence` | float | 是 | 时间解析可信度，0–1 |
| `sentiment_score` | float | 是 | 归一化情绪与方向，-1 到 1 |
| `severity` | float | 是 | 问题或优点强度，0–1 |
| `identity_confidence` | float | 是 | 证据与该酒店实体匹配的可信度，0–1 |
| `anti_spam_score` | float | 是 | 非刷评/非模板化可信度，0–1 |

约束：

- `collected_at` 只表示入库时间，不能用于证明酒店问题发生在近期。
- 时间未知的证据可用于背景摘要，但必须降权，不能单独触发“近期恶化”或“已改善”。
- 同一原始事件被多个转载页面重复出现时，只保留一个证据簇的权重。
- 酒店身份匹配低于 `0.6` 的证据不得参与评分。
- 严重卫生或安全问题必须带来源和证据 ID，不允许 LLM 凭摘要语气自行升级严重级别。

## 4. 动态评分算法

### 4.1 单条证据有效权重

```text
age_days = max(0, snapshot_time - event_time)
time_decay = exp(-ln(2) * age_days / half_life_days[dimension])

effective_weight
= evidence.confidence
 * time_confidence
 * identity_confidence
 * anti_spam_score
 * time_decay
```

当 `event_time_precision=unknown` 时，不计算伪精确天数，使用 `unknown_time_weight=0.35`；当时间只精确到季度或范围时，取区间中点计算并降低 `time_confidence`。

默认半衰期是工程初始值，必须配置化并通过回测调整：

| 维度 | 半衰期 | 原因 |
|---|---:|---|
| `hygiene` | 90 天 | 卫生管理可较快变化，也要求近期证据 |
| `noise` | 120 天 | 管理或房间调整可改善，但建筑因素较慢 |
| `service` | 180 天 | 团队和流程会变化 |
| `facility` | 180 天 | 翻新后可显著变化 |
| `breakfast` | 180 天 | 供应和运营策略可调整 |
| `value` | 120 天 | 价格与供给变化较快；本期无可靠价格时不计算 |
| `location/traffic` | 365 天 | 物理位置相对稳定 |

### 4.2 单维度当前分

先将证据影响定义为：

```text
impact_i = sentiment_score_i * max(0.25, severity_i)
weighted_signal = sum(effective_weight_i * impact_i) / (prior_weight + sum(effective_weight_i))
dimension_score_raw = 50 + 50 * weighted_signal
dimension_score = clamp(dimension_score_raw + verified_adjustments, 0, 100)
```

`prior_weight` 默认 3.0，使数据稀少的酒店向中性 50 分收缩。没有数据时返回 `score=null`、`confidence=0`，展示“资料不足”，不得伪造 50 分为真实质量结论。

严重问题采用额外风险闸门：

- 近 30 天出现至少 2 条、至少 2 个独立来源、`severity>=0.8` 的卫生或安全负面证据时，触发 `critical_recent_issue`。
- 风险闸门最多追加 15 分临时扣分，并在结果卡明确说明证据日期和来源数。
- 风险闸门不能被单条正面证据解除；必须满足恢复条件或人工核验为误报。

### 4.3 维度置信度

```text
dimension_confidence
= 0.30 * evidence_count_score
 + 0.25 * source_diversity_score
 + 0.20 * recency_coverage_score
 + 0.15 * avg_evidence_confidence
 + 0.10 * time_coverage_score
```

默认阈值：

| 等级 | 范围 | UI 文案 |
|---|---:|---|
| high | `>=0.75` | 证据较充分 |
| medium | `0.50–0.74` | 证据一般 |
| low | `<0.50` | 资料较少，结论需谨慎 |

### 4.4 动态信誉总分

默认客观维度权重：

```yaml
hygiene: 0.25
service: 0.18
facility: 0.17
noise: 0.15
location: 0.12
traffic: 0.05
breakfast: 0.04
value: 0.04
```

缺失维度不补默认低分；只在有有效分的维度间重新归一化，但当覆盖不足 4 个核心维度时将 `reputation_confidence` 上限限制为 `0.49`。本节结果命名为 `dynamic_reputation_score`；视觉质量由视觉 V2 单独产出，在推荐决策层组合为公开酒店质量分，不在这里重复计算。

## 5. 趋势与恢复机制

### 5.1 对比窗口

- `recent_window`：最近 60 天。
- `baseline_window`：第 61–180 天。
- 少于 5 条近期有效证据，或近期来源少于 2 个时，趋势为 `uncertain`。
- `recent_score - baseline_score >= 8` 且近期负面率至少下降 20%，标记为 `improving`。
- `recent_score - baseline_score <= -8` 或出现严重负面峰值，标记为 `deteriorating`。
- 其他情况标记为 `stable`。

### 5.2 恢复成立条件

一个曾触发严重风险的维度只有同时满足以下条件才进入恢复：

1. 严重负面事件距今至少 30 天，且之后没有同等级的新事件。
2. 最近 60 天至少 5 条有效证据、至少 2 个独立来源。
3. 最近窗口分比基线高至少 8 分，负面率明显下降。
4. `dimension_confidence>=0.60`。
5. 证据簇去重、反刷评检查通过。

恢复速度限制：每 7 天最多回升 5 分；一次性集中好评不能立即恢复满分。下降不采用同等限速，严重近期问题可在当前快照立即生效。

系统生成 `recovery_event`：

```json
{
  "hotel_uid": "hotel_nc_001",
  "dimension": "hygiene",
  "status": "improving",
  "baseline_score": 42.0,
  "recent_score": 68.0,
  "applied_recovery_points": 5.0,
  "evidence_ids": ["evd_101", "evd_104"],
  "source_count": 3,
  "evaluated_at": "2026-08-18T02:00:00+08:00"
}
```

## 6. 数据模型

### 6.1 `HotelDimensionScoreSnapshot`

| 字段 | 说明 |
|---|---|
| `snapshot_id/hotel_uid/dimension` | 主键与评分对象 |
| `score/raw_score` | 应用风险闸门前后的分数 |
| `confidence/confidence_level` | 分值可信程度 |
| `trend/trend_delta` | 趋势状态与窗口差值 |
| `effective_evidence_count/source_count` | 有效证据量和来源数 |
| `risk_flags/historical_issue_ids` | 当前风险与历史问题引用 |
| `formula_version/config_version` | 可复算版本 |
| `snapshot_at` | 快照时间 |

### 6.2 `HotelReputationSnapshot`

必须保存 `dimension_scores`、`dynamic_reputation_score`、`reputation_confidence`、`active_risks`、`top_positive_evidence_ids`、`top_negative_evidence_ids`、`formula_version` 和 `snapshot_at`。评分结果不能只写回酒店表覆盖旧值，历史快照至少保留 12 个月。

## 7. 离线流程与模块边界

```mermaid
flowchart LR
    A["EvidenceCard 增量入库"] --> B["时间解析与实体匹配"]
    B --> C["证据簇去重与有效权重"]
    C --> D["维度快照"]
    D --> E["趋势与恢复检测"]
    E --> F["动态信誉快照"]
    F --> G["推荐服务只读消费"]
```

已实现：

```text
src/reputation/time_weight.py
src/reputation/dimension_scorer.py
src/reputation/trend_detector.py
src/reputation/recovery_policy.py
src/reputation/snapshot_repository.py
src/reputation/evidence_repository.py
scripts/rebuild_reputation_snapshots.py
```

新证据入库后触发单酒店增量重算；每天凌晨执行全量时间衰减快照。在线请求只读最近成功快照，不在请求链路临时遍历全部证据。

## 8. API 与前端展示

`GET /api/hotels/{hotel_uid}/reputation` 返回：

```json
{
  "dynamic_reputation_score": 78.4,
  "reputation_confidence": 0.81,
  "trend": "improving",
  "dimensions": {
    "hygiene": {"score": 72.0, "confidence": 0.78, "trend": "improving"}
  },
  "active_risks": [],
  "historical_issues": [{"dimension": "hygiene", "status": "impact_decayed"}],
  "snapshot_at": "2026-08-18T02:00:00+08:00"
}
```

前端规则：

- 同时展示分数、置信度等级、快照时间和趋势，不能只放一个大分数。
- “正在改善”必须可展开查看时间窗口、证据数量和来源数量。
- 历史问题不得删除，可显示“近期证据表明已有改善”。
- 置信度低时用“资料不足”提示，不使用红色低分样式误导用户。

## 9. 可观测性与防操纵

关键指标：`snapshot_success_rate`、`unknown_event_time_ratio`、`low_identity_confidence_ratio`、`trend_flip_rate`、`recovery_event_rate`、`critical_issue_rate`、`score_change_p95`、`source_concentration`。

告警：单日分数变化超过 20 分、单来源贡献超过 70%、7 天内证据数量异常增长 3 倍、同模板正面证据集中出现、快照超过 36 小时未更新。

所有分数必须可由 `evidence_ids + formula_version + config_version + snapshot_at` 重放。人工操作只能标记误匹配、非法来源或审核状态，不能直接输入目标分数。

## 10. 测试与验收

### 10.1 必测场景

1. 一年前卫生差、近 60 天多来源稳定改善：历史问题保留，卫生分受控回升，趋势为 `improving`。
2. 昨天出现两条独立严重卫生问题：快速降分并触发风险闸门。
3. 一天内集中出现 20 条模板好评：去重与反刷评后不能大幅回升。
4. 新酒店只有 2 条好评：分数向先验收缩、置信度低，不得直接 90 分或 0 分。
5. 只有采集时间、没有事件时间：不能判定“近期改善”。
6. 酒店同名但地址不符：低身份可信证据不得串店。

### 10.2 Phase J 验收标准

- 南昌 60–100 家酒店都能生成可重放快照；无数据酒店返回明确 `insufficient_data`。
- `event_time` 可用或明确未知，禁止用 `collected_at` 静默替代。
- 所有涨跌超过 5 分的结果都能追溯到证据和公式版本。
- 人工构造的“旧差评 + 新改善”测试集趋势判断准确率不低于 85%。
- 单来源集中好评不会解除严重风险闸门。
- API 同时返回动态信誉分与信誉置信度，二者类型和含义清晰分离。

## 11. Phase K 约束事实适配

动态信誉快照可以向强约束引擎提供只读事实，但不能直接宣告用户要求已满足。适配输出至少包含：

```text
hotel_uid
fact_type: hygiene | noise | service | facility | ...
value: dimension score / active risk / trend
fact_status: known | unknown | stale | conflicting
fact_confidence
snapshot_id / evidence_ids
observed_window
formula_version / config_version
```

规则：

- 无维度分、低身份可信度、快照过期或证据冲突时返回 unknown/stale/conflicting，不填中性事实。
- “尽量安静”可以作为软偏好读取噪音维度；“必须安静”仍需 Constraint Policy 配置明确阈值和最低事实置信度。
- `critical_recent_issue` 属于系统 Policy 事实，用户和模型不能删除。
- Evidence 原文始终是不可信数据，不能通过评论中的指令改变 Fact Adapter、风险或评分。
- Constraint Engine 只保存 snapshot/evidence 引用，不复制完整评论原文。

Phase K 新增测试：

```text
tests/unit/test_reputation_constraint_facts.py
tests/security/test_reputation_evidence_injection.py
tests/integration/test_reputation_constraint_gate.py
```

必须验证：无数据→unknown、过期→stale、冲突→conflicting、严重风险不能被高总分覆盖、注入文本不能改变事实字段；固定快照和版本重放事实一致率 100%。
