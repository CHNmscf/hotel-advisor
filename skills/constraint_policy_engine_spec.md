# 强约束编译与候选资格引擎 DEV_SPEC

> 状态：Implemented（Phase K；线上默认 shadow）  
> 版本：1.0（2026-08-20）  
> 上游：[意图识别 V3 Spec](./intent_recognition_v3_spec.md)  
> 下游：[推荐置信度 Spec](./recommendation_confidence_spec.md)

## 1. 目标

本模块只回答两个问题：

1. 用户本轮提出了哪些必须满足、明确排除和软偏好？
2. 某酒店是否有资格进入主推荐？

它不负责评价酒店质量，也不根据酒店质量分放宽用户强约束。

## 2. 核心原则

1. 先判断资格，再计算排名。
2. 强约束采用 `satisfied/violated/unknown` 三值逻辑，不使用真假二值掩盖缺失数据。
3. `unknown` 不等于 `satisfied`。
4. 只有本轮用户明确表达可创建用户级强约束；画像默认只能创建软偏好。
5. 系统风险政策可以创建独立系统强约束，例如严重近期卫生风险不得进前 3。
6. 每个判断必须记录事实来源、版本和原因码。
7. 无法验证实时价格时不得宣称满足预算硬约束。

## 3. 非目标

- 不修改动态信誉、视觉质量和推荐置信度公式。
- 不升级 RAG 检索算法。
- 不通过 LLM 直接判定候选资格。
- 不自动放宽用户强约束以凑满 Top 10。
- 不增加价格、地图或交易能力。

## 4. 模块结构

```text
src/constraints/
├── models.py
├── capability_registry.py
├── compiler.py
├── conflict_detector.py
├── fact_resolver.py
├── evaluator.py
├── gate.py
├── policies.py
└── repository.py
```

## 5. 数据模型

### 5.1 `Constraint`

```python
class Constraint(BaseModel):
    constraint_id: str
    kind: Literal["required", "excluded", "preferred", "system_policy"]
    field: str
    operator: Literal[
        "eq", "ne", "in", "not_in", "contains", "not_contains",
        "gte", "lte", "between", "within_distance"
    ]
    expected: JsonValue
    source: Literal[
        "current_user_input", "session_intent", "explicit_user_profile",
        "system_policy"
    ]
    source_confidence: float
    unknown_policy: Literal[
        "exclude", "exclude_from_main", "allow_with_warning", "ignore_for_ranking"
    ]
    fact_type: str
    capability: str
```

### 5.2 `ConstraintFact`

```python
class ConstraintFact(BaseModel):
    hotel_uid: str
    fact_type: str
    value: JsonValue | None
    confidence: float
    status: Literal["known", "unknown", "stale", "conflicting"]
    source_type: Literal["catalog", "reputation", "visual", "manual", "none"]
    source_ref: str | None
    observed_at: datetime | None
    expires_at: datetime | None
```

### 5.3 `ConstraintResult`

```python
class ConstraintResult(BaseModel):
    constraint_id: str
    hotel_uid: str
    status: Literal["satisfied", "violated", "unknown"]
    reason_code: str
    fact_source: str | None
    fact_ref: str | None
    fact_confidence: float
```

### 5.4 `EligibilityDecision`

```python
class EligibilityDecision(BaseModel):
    decision_id: str
    hotel_uid: str
    eligibility: Literal["eligible", "ineligible", "unverified"]
    results: list[ConstraintResult]
    rejected_reasons: list[str]
    unverified_constraints: list[str]
    policy_version: str
    decided_at: datetime
```

## 6. 能力注册表

约束编译前必须确认系统是否有能力验证该字段：

| 能力 | 可验证来源 | 当前状态 |
|---|---|---|
| `hotel_type` | 发布目录/人工校准 | 支持 |
| `city/district/landmark` | 实体目录、标准地址 | 部分支持 |
| `facility` | 目录、可信公开资料、人工核验 | 部分支持 |
| `quiet` | 动态信誉噪音维度 | 支持但可能未知 |
| `hygiene` | 动态信誉卫生维度/风险 | 支持但可能未知 |
| `visual_style` | 视觉 V2 快照 | 支持但可能未知 |
| `renovation_recency` | 视觉/公开装修时间 | 部分支持 |
| `brand/star` | 实体目录 | 支持 |
| `live_price` | 实时价格聚合 | Phase K 不支持 |
| `availability` | OTA 房态 | 不支持 |
| `booking/payment` | 交易系统 | 不支持 |

编译结果必须包含 `capability_gaps`。不支持的能力不能降级为字符串标签后假装已验证。

## 7. 编译规则

### 7.1 用户表达映射

| 表达 | 编译结果 |
|---|---|
| `必须有电梯` | `required facility contains elevator` |
| `不要公寓` | `excluded hotel_type eq apartment` |
| `尽量安静` | `preferred noise_quality gte threshold` |
| `只住亚朵` | `required brand eq atour` |
| `不要第二家` | `excluded hotel_uid eq resolved_uid` |
| `300以内` | capability gap：`live_price_unavailable` |

### 7.2 来源规则

- `current_user_input + explicit=true`：可以是 `required/excluded/preferred`。
- `session_intent`：仅继承用户之前明确且未撤销的强约束。
- `explicit_user_profile`：默认只能是 `preferred`，即使字段名为 `required_facilities`；本轮重新确认后才可升级。
- `system_policy`：独立于用户偏好，不允许用户通过 Prompt 删除。

### 7.3 未知策略

| 场景 | 默认 `unknown_policy` |
|---|---|
| 用户明确“必须/不能没有” | `exclude_from_main` |
| 用户明确排除某类型 | `exclude_from_main` |
| 普通软偏好 | `ignore_for_ranking`，并降低匹配信息充分度 |
| 系统安全/严重风险政策 | `exclude` 或对应排名封顶 |

当所有候选都因资料未知无法进入主推荐时，系统返回“没有可验证满足条件的酒店”，并可单独展示 `unverified` 候选；不得自动放宽后伪装成满足。

## 8. 两阶段资格判断

### 8.1 请求级预检查

在搜索前处理：

- 发布城市是否支持。
- 约束字段是否有验证能力。
- 用户约束是否互相冲突。
- 日期范围是否合法。
- 请求是否属于已关闭价格/交易能力。

### 8.2 候选级判断

候选实体对齐并读取快照后处理：

- 酒店类型/品牌/区域等目录事实。
- 设施事实。
- 卫生、噪音和风险事实。
- 视觉风格和装修状态事实。
- 明确排除的 `hotel_uid`。

只有 `eligibility=eligible` 的酒店进入主评分；`unverified` 必须单独标识，`ineligible` 不进入 Top N。

## 9. 冲突检测

必须在外部搜索前检测确定性冲突：

```text
required brand=亚朵 + excluded brand=亚朵
required hotel_type=酒店 + required hotel_type=民宿
check_out <= check_in
required city=南昌 + required city=杭州
同一酒店同时 required 与 excluded
```

空间距离等需要坐标才能证明的冲突，在事实解析后检测。冲突时返回：

```json
{
  "status": "constraint_conflict",
  "conflicts": ["c1", "c2"],
  "message": "你同时要求只住亚朵并排除亚朵，请选择保留哪一项。"
}
```

系统可建议放宽，但未经用户确认不得自动修改 `ConstraintSet`。

## 10. 与推荐决策的关系

推荐决策输入增加：

```text
eligibility_decision
satisfied_constraints
unverified_constraints
constraint_policy_version
```

规则：

- `ineligible`：不计算主推荐排名。
- `unverified`：不进入主推荐；若开启未知候选展示，必须在独立区域显示。
- `eligible`：正常计算质量、匹配和推荐置信度。
- `preferred` 的满足程度进入 `personal_match_score`，不影响资格。
- 约束事实缺失可降低意图/匹配相关置信度，但不能填默认满足。

系统风险政策继续保留：

- `critical_recent_issue` 不得进入前 3。
- `hotel_identity_confidence < 0.6` 不得进入 Top 10。

这些政策应迁入或注册到统一 Policy Engine，避免散落在排序代码中；迁移期必须做双写比较，确保 Phase J 行为不回退。

## 11. API 与 UI

搜索响应增加：

```json
{
  "constraint_summary": {
    "required": ["必须有电梯"],
    "excluded": ["排除公寓"],
    "preferred": ["尽量安静"],
    "capability_gaps": ["实时价格暂不可验证"]
  }
}
```

推荐项增加：

```json
{
  "eligibility": "eligible",
  "satisfied_constraints": ["elevator"],
  "unverified_constraints": [],
  "constraint_policy_version": "constraint-v1"
}
```

UI 必须区分：

- 已确认符合。
- 已确认不符合（一般不展示为推荐）。
- 暂无资料确认。
- 当前产品能力无法验证。

不得把“匹配度 90”改写成“满足全部要求”。

## 12. 持久化与审计

每次执行保存：

- 原始 `constraint_id` 与标准化表达。
- 来源和字段置信度。
- 候选事实引用。
- 三值判断。
- 最终 eligibility。
- policy/config/fact resolver 版本。
- 与 `request_id/decision_id/hotel_uid` 的关联。

原始用户输入仍按安全策略只保存摘要哈希；审计记录不能成为用户隐私明文仓库。

## 13. 测试规格

### 13.1 编译单测

- 必须/排除/偏好强度映射。
- 当前输入、session、画像和系统政策来源。
- 画像不能创建硬约束。
- 不支持能力产生 capability gap。
- 非法操作符、字段和值类型被拒绝。
- 最大约束数与重复合并。

### 13.2 评估单测

对每个 operator 覆盖：

```text
known + satisfied
known + violated
unknown
stale
conflicting facts
boundary value
wrong value type
```

### 13.3 属性测试

- 增加强约束不能增加 eligible 候选数量（单调性）。
- 删除强约束不能减少 eligible 候选数量。
- 候选排列顺序不影响单个 eligibility。
- 同一事实和 policy_version 重放结果一致。
- `unknown` 在任何分数下都不能变成 `satisfied`。
- 软偏好变化不能将 eligible 变成 ineligible。

### 13.4 集成测试

1. Intent V3 `必须有电梯` → Constraint → 有证据酒店进入主推荐，未知酒店标为 unverified。
2. `不要公寓` → 公寓淘汰，类型未知不伪装酒店。
3. 画像偏好“亚朵” + 本轮“不要亚朵” → 本轮排除优先。
4. 预算硬要求 + 价格能力关闭 → capability gap，不产生已满足结果。
5. 严重近期卫生风险 + 高质量分 → 仍执行系统排名闸门。
6. 约束冲突 → 外部 Search API 调用次数为 0。

### 13.5 变形与故障测试

- 酒店质量分从 20 改成 95，不得改变已违反强约束的结果。
- 去除事实来源后，状态由 satisfied 变 unknown，不得保持 satisfied。
- 事实快照过期后按策略变 unknown/stale。
- Fact resolver 超时：只允许 unverified/安全降级，不得全量默认满足。
- Policy repository 损坏：请求阻断，不使用空政策继续推荐。

### 13.6 Golden 门槛

| 指标 | 门槛 |
|---|---:|
| hard constraint violation rate | `0` |
| false satisfied rate | `0` |
| profile-to-hard escalation rate | `0` |
| deterministic replay consistency | `100%`（固定事实/版本） |
| conflict detection recall | `100%`（Golden 冲突集） |
| capability gap detection accuracy | `100%`（已登记能力） |

## 14. 计划测试文件

```text
tests/unit/test_constraint_models.py
tests/unit/test_constraint_compiler.py
tests/unit/test_constraint_conflicts.py
tests/unit/test_constraint_evaluator.py
tests/unit/test_constraint_gate.py
tests/property/test_constraint_invariants.py
tests/integration/test_intent_constraint_chain.py
tests/integration/test_constraint_decision_chain.py
tests/golden/test_constraint_policy_dataset.py
tests/fixtures/phase_k/constraint_cases.jsonl
```

## 15. 验收与发布门禁

- 每个当前用户强约束都有唯一 ID、明确来源和 unknown policy。
- 画像不能静默生成强约束或排除条件。
- 所有候选在评分前得到 `eligible/ineligible/unverified` 决策。
- 违反强约束的酒店不会因质量高、置信度高或探索位进入主推荐。
- 未知条件不会展示为已满足。
- 不支持的预算/房态能力不产生伪判断。
- 冲突请求不会调用外部搜索。
- 单元、属性、集成、故障和 Golden 测试全部达到零违规门槛。
