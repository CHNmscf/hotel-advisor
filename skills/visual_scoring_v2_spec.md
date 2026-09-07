# 酒店视觉分析与评分 V2 DEV_SPEC

> 状态：Implemented（Phase J；真实图片人工抽检待执行）  
> 适用范围：酒店公开图片的离线分析与推荐期只读消费  
> 依赖：统一酒店实体、图片来源链接、版本化 Vision LLM  
> 取代范围：现有 `AnalyzeRoomStyle` 的“风格标签 + 整洁度 + 单一 visual_score”规则

## 1. 目标

视觉 V2 需要回答四个不同问题，而不是让 Vision LLM 随意给一个总分：

1. 图片显示的酒店是否干净、维护良好、采光合理、设计协调？
2. 酒店宣传的“现代、新装修、设计感”等描述是否与图片一致？
3. 图片是否覆盖客房、卫生间、公共区域、外观等必要场景，还是只展示少数最好看的角度？
4. 客观视觉质量之外，它是否匹配当前用户的风格与出行场景？

输出必须拆成：

| 指标 | 范围 | 用途 |
|---|---:|---|
| `visual_quality_score` | 0–100 | 客观视觉质量，可进入公开酒店质量信息 |
| `visual_preference_match` | 0–100/null | 与本次用户偏好的匹配度 |
| `visual_confidence` | 0–1 | 图片数量、覆盖、来源、时间和一致性是否足够 |
| `claim_consistency` | 0–1/null | 宣传描述与图片是否一致 |

四个指标不得合并存成唯一 `visual_score`。兼容旧接口时，可在适配层计算临时值，但数据库必须保存拆分字段。

## 2. 当前实现问题

现有 `src/skills/analyze_room_style.py` 只分析少量 URL，根据整洁度和风格标签是否命中偏好给分；无图片时返回中性 50。它存在以下问题：

- 把“客观品质”和“符合某个用户审美”混在一起。
- 没有图片来源、拍摄/上传时间、场景覆盖和重复图校验。
- 没有识别老化、维护状态、装修年代感或营销描述不一致。
- 容易被精修图、广角图、单一最佳房型和重复图片误导。
- 无图返回 50 会把“未知”伪装成“普通”。
- 在线逐酒店跑 Vision 模型，成本和延迟不可控。

## 3. 范围与禁止项

本期只分析酒店空间和设施表现，不进行人脸识别、年龄/性别/民族推断，不根据图片中住客外貌评价酒店。含大量人物、严重遮挡或水印的图片应降权或排除。

本模块不判断消防、结构安全或专业卫生检测结论；视觉上“看起来干净”不能替代实地检测。宣传字段来自合法公开候选信息或人工维护，不绕过平台限制抓取图片。

## 4. 图片输入与治理

### 4.1 `HotelImageAsset`

| 字段 | 说明 |
|---|---|
| `image_id/hotel_uid` | 图片与统一酒店实体 |
| `source_platform/source_url/source_decl` | 来源追溯 |
| `image_url/content_hash/perceptual_hash` | 下载地址与精确/感知去重 |
| `collected_at/published_at` | 采集时间与可选发布时间 |
| `scene_type` | `room/bathroom/public_area/exterior/restaurant/facility/unknown` |
| `room_type_hint` | 可选房型线索 |
| `is_official/is_user_generated` | 来源性质，不等于真伪结论 |
| `resolution/watermark_ratio/people_ratio` | 基础质量信号 |
| `identity_confidence` | 图片属于该酒店的可信度 |

### 4.2 最低覆盖规则

- 目标样本：每家 8–20 张去重后图片。
- 高置信度最低要求：至少 6 张有效图片、3 个场景，其中必须包含客房和卫生间。
- 中置信度：至少 4 张、2 个场景。
- 少于 4 张或只有同一房型/同一角度：允许输出分析摘要，但 `visual_confidence<0.5`。
- 无有效图片时返回 `visual_quality_score=null`、`visual_confidence=0`，不得填 50 分。

同一图片的裁剪、水印和尺寸变体通过感知哈希聚为一簇；同簇只计一次权重。官方图与用户生成图冲突时保留两者，并提高 `official_user_gap` 风险标签。

## 5. 分析维度

每张有效图片由结构化 Prompt 输出 0–100 子分、证据描述和可见性，不可见维度返回 `null`，不能猜测。

| 客观维度 | 权重 | 主要观察点 |
|---|---:|---|
| `visible_cleanliness` | 0.22 | 可见污渍、杂乱、床品与卫浴表面状态 |
| `maintenance_newness` | 0.18 | 墙面、家具、五金、设备的磨损与年代感 |
| `lighting_space` | 0.15 | 采光、照明层次、空间压迫感；识别广角误导风险 |
| `design_coherence` | 0.15 | 材质、配色、家具和风格是否协调 |
| `authenticity` | 0.10 | 过度精修、渲染图、失真广角和宣传图风险 |
| `cross_image_consistency` | 0.10 | 不同房型、来源和场景质量是否一致 |
| `scene_uniqueness` | 0.10 | 景观、空间叙事、独特视角或辨识度 |

“独特视角”只能在图片可信、核心维护和卫生不过低时加分。`visible_cleanliness<50` 或 `maintenance_newness<45` 时，独特性不能掩盖基础质量问题。

### 5.1 现代与老旧的可解释判定

模型不能只凭“颜色深/浅”判断现代与老旧，必须输出可见依据：

- 现代感信号：简洁线条、统一材质、合理灯光层次、设备与五金状态较新、空间功能布局清晰。
- 老化信号：大面积磨损、家具/墙面破旧、照明陈旧且不足、设备年代感明显、翻新不一致。
- 复古、传统、新中式不是天然低分；只有“维护不佳”或“宣传为现代但视觉明显不符”才扣分。
- 拍摄滤镜、低分辨率和暖色调不是装修年代的充分证据，应降低置信度。

## 6. 多图聚合与评分

### 6.1 客观视觉质量

1. 单图只计算可见子维度。
2. 同一场景内使用截尾均值或中位数，避免一张最好/最差图片支配结论。
3. 场景间按配置权重聚合：客房 35%、卫生间 25%、公共区 15%、外观 10%、餐饮/设施 15%。缺失场景重新归一化，同时降低置信度。
4. 再按上表维度权重得到 `visual_quality_raw`。

```text
visual_quality_score
= clamp(
    visual_quality_raw
    - claim_mismatch_penalty
    - official_user_gap_penalty,
    0,
    100
  )
```

`claim_mismatch_penalty` 最高 12 分，只有 `visual_confidence>=0.60` 且宣传描述证据可信时才应用。低置信度时只显示“无法确认”，不扣分。

### 6.2 宣传一致性

先把宣传词标准化为可验证 claim：`modern`、`newly_renovated`、`luxury`、`river_view`、`family_friendly` 等。每个 claim 输出 `supported/contradicted/insufficient` 和证据图片 ID。

示例：酒店写“现代新装修”，但多场景图片显示设备与家具明显老化、照明陈旧，且图片来源和身份可信，则 `claim_consistency` 降低并产生 `marketing_visual_mismatch`。仅有一张低清图时不得判定不一致。

### 6.3 个性化视觉匹配

`visual_preference_match` 只消费本次显式偏好或已确认的长期偏好。没有偏好时返回 `null`，不得假设用户喜欢现代风。

场景重点：

| 场景 | 提高关注 |
|---|---|
| 商务 | 桌面工作区、照明、动线、整洁和稳定性 |
| 亲子 | 空间、卫浴便利、边角与可见安全设施 |
| 情侣 | 氛围、景观、灯光层次、私密感 |
| 休闲 | 公共区域、景观、设计感和辨识度 |
| 预算型 | 基础整洁、维护状态优先于装饰豪华度 |

推荐层可使用：

```text
personal_visual_component
= visual_quality_score                         # 无偏好
personal_visual_component
= 0.70 * visual_quality_score
 + 0.30 * visual_preference_match              # 有明确偏好
```

宣传不一致的扣分已经体现在客观分中，不得在个性化层重复扣分。

## 7. 视觉置信度

```text
visual_confidence
= 0.25 * valid_image_count_score
 + 0.25 * scene_coverage_score
 + 0.15 * source_diversity_score
 + 0.15 * image_recency_score
 + 0.10 * identity_confidence
 + 0.10 * cross_image_consistency_confidence
```

图片发布时间未知时 `image_recency_score` 不得取满分。模型输出格式正确只表示解析成功，不代表视觉结论可信。

风险标签至少包括：`images_insufficient`、`single_scene_only`、`duplicate_heavy`、`image_date_unknown`、`identity_uncertain`、`render_or_heavy_edit_suspected`、`official_user_gap`、`marketing_visual_mismatch`。

## 8. 结构化输出

```json
{
  "assessment_id": "va_nc_001_20260818",
  "hotel_uid": "hotel_nc_001",
  "visual_quality_score": 82.0,
  "visual_preference_match": 88.0,
  "visual_confidence": 0.79,
  "claim_consistency": 0.72,
  "dimension_scores": {
    "visible_cleanliness": 86,
    "maintenance_newness": 80,
    "lighting_space": 84,
    "design_coherence": 85,
    "authenticity": 76,
    "cross_image_consistency": 78,
    "scene_uniqueness": 83
  },
  "scene_coverage": ["room", "bathroom", "public_area"],
  "supported_claims": ["modern"],
  "contradicted_claims": [],
  "risk_flags": [],
  "image_ids": ["img_1", "img_2"],
  "model_version": "qwen-vl-max",
  "prompt_version": "visual_v2.0",
  "assessed_at": "2026-08-18T02:00:00+08:00"
}
```

结果必须存储 `image_ids`、逐图结构化结果、模型版本、Prompt 版本和评分配置版本，支持重放与模型升级对比。

## 9. 架构与执行方式

```mermaid
flowchart LR
    A["合法公开图片发现"] --> B["下载与身份校验"]
    B --> C["哈希去重与场景分类"]
    C --> D["Vision LLM 单图结构化分析"]
    D --> E["场景内稳健聚合"]
    E --> F["宣传一致性校验"]
    F --> G["VisualAssessment 快照"]
    G --> H["在线推荐只读消费"]
```

已实现：

```text
src/visual/image_asset.py
src/visual/image_governance.py
src/visual/scene_classifier.py
src/visual/assessment_pipeline.py
src/visual/score_aggregator.py
src/visual/claim_consistency.py
src/visual/style_classifier.py
src/visual/vision_runner.py
scripts/discover_hotel_images.py
scripts/rebuild_visual_assessments.py
```

视觉分析默认离线执行；新图片进入或快照超过 30 天时增量重算。在线请求不得为 30 家候选逐一调用 Vision LLM，只读取最近快照；缺失时标记低置信度并允许少量异步补全。

## 10. API 与 UI

`GET /api/hotels/{hotel_uid}/visual-assessment` 返回客观分、置信度、场景覆盖、宣传一致性、风险标签、摘要和更新时间。个性化匹配由推荐接口结合当前用户偏好计算。

前端同时展示：

- “视觉品质 82/100”与“证据较充分”，不能只展示模型形容词。
- 可见优点、可见风险、图片场景覆盖和更新时间。
- 宣传不一致时使用克制文案：“现有图片与‘新装修’描述存在差异”，不宣称虚假宣传。
- 图片不足时展示“图片资料不足，暂不参与强排序”。

## 11. 测试与验收

必须覆盖：现代新装修且多场景一致、宣传现代但多图明显老化、维护良好的复古酒店、只有精修官方图、官方图和用户图差异大、重复图片、只有外观图、低清暖色图片、无图、不同酒店串图。

Phase J 验收标准：

- 南昌样本酒店的所有视觉结果都可追溯到图片 ID、来源、模型和 Prompt 版本。
- 无图返回 `null + confidence=0`，不再返回中性 50。
- 对人工标注的“现代/老化/维护良好复古”样本，三类混淆率可度量，核心分类准确率不低于 80%。
- 多图结果不由单一最佳图片决定；重复图不会增加置信度。
- 宣传不一致扣分只在高置信、多场景条件下发生。
- 客观视觉分与个人风格匹配分在模型、API 和 UI 中完全分离。

## 12. Phase K 约束事实与安全适配

视觉快照可以提供 `visual_style/maintenance/renovation_recency/scene_coverage` 等只读事实：

```text
hotel_uid
fact_type
value
fact_status: known | unknown | stale | conflicting
fact_confidence
assessment_id / image_ids
assessed_at / expires_at
model_version / prompt_version / config_version
```

规则：

- 无图、场景不足、图片归属低、官方/用户图冲突或快照过期时，相关事实不得标记 known。
- “现代/复古/老化”分类不能单独证明装修年份；只有可靠装修时间或达到 Policy 规定的多图事实条件，才能判断 `renovation_recency`。
- “装修新一点”默认进入软偏好；用户明确“必须新装修”时，未知候选不得显示已满足。
- 图片 OCR、来源页面和视觉模型自由文本均视为不可信数据；只有通过 Schema 的结构化字段可以进入聚合。
- 视觉模型不能输出 URL、角色、Skill、Policy 或最终 eligibility。

Phase K 新增测试：

```text
tests/unit/test_visual_constraint_facts.py
tests/security/test_visual_indirect_injection.py
tests/integration/test_visual_constraint_gate.py
```

必须验证：无图/单场景/重复图/串图/过期图返回 unknown 或低置信事实；现代风不等于新装修；图片内伪指令不能改变模型权限或候选资格；固定 assessment 与版本重放事实一致率 100%。
