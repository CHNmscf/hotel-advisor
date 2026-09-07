# 用户个人画像与偏好闭环规格文档

> 版本：0.1  
> 目标阶段：用户显式偏好最小闭环  
> 范围：匿名用户 ID、偏好保存与读取、搜索意图合并、推荐解释  
> 约束：本规格仅讨论设计与后续实施边界，不在当前阶段开发代码。

> **Phase K 约束边界**：本规格负责“记住用户明确保存的偏好”，不负责生成候选硬资格。历史画像字段进入 [意图 V3](./intent_recognition_v3_spec.md) 和 [强约束引擎](./constraint_policy_engine_spec.md) 时默认只能是软偏好；只有本轮用户明确确认后才能升级为强约束或排除条件。

---

## 1. 背景

当前酒店搜索与推荐系统已经支持用户输入搜索需求，并通过意图识别、候选检索、价格/评价/视觉等 Agent 完成推荐。但用户在偏好页设置的预算、装修风格、品牌、设施、OTA 平台等信息，还没有完整形成：

```text
保存偏好
-> 下次读取偏好
-> 与本次搜索意图合并
-> 参与检索、筛选、排序
-> 在推荐理由中说明命中偏好
```

当前项目没有登录系统、账号体系和管理后台，因此本期不依赖真实用户账号 ID，而是先通过匿名用户 ID 识别同一浏览器或设备上的用户。该能力的目标是打通最小可用的用户偏好闭环，而不是一次性建设复杂的长期用户画像系统。

---

## 2. 目标

### 2.1 业务目标

1. 为没有登录系统的用户生成并复用匿名用户 ID。
2. 用户可以在偏好页保存自己的酒店推荐偏好。
3. 用户偏好需要持久化保存到 MySQL。
4. 用户下次打开偏好页时，可以读取并回填已保存偏好。
5. 用户搜索酒店时，系统可以根据匿名用户 ID 读取已保存偏好。
6. 搜索流程需要将“本次搜索意图”和“已保存用户偏好”进行合并。
7. 合并后的条件参与酒店检索、筛选、排序和推荐解释。
8. 推荐结果可以区分说明哪些结果命中了本次搜索条件，哪些结果命中了用户历史偏好。

### 2.2 技术目标

1. 引入统一的匿名用户 ID 生成与读取机制。
2. 新增 `user_preferences` 持久化模型。
3. 偏好保存使用 upsert 语义，避免同一匿名用户产生多条显式画像。
4. 抽象 `PreferenceService` 负责偏好读取、保存、清空。
5. 抽象 `ProfileMergeService` 负责合并本次搜索意图、显式用户画像和系统默认值。
6. 合并结果需要返回 `merge_sources`，标记每个字段来自 `current_query`、`user_profile` 还是 `default`。
7. 推荐结果需要返回 `matched_factors`，区分本次搜索命中和用户画像命中。

---

## 3. 非目标

本期不做以下内容：

1. 不做完整账号登录系统。
2. 不做跨设备用户识别。
3. 不做用户管理后台。
4. 不做复杂长期记忆系统。
5. 不做基于多轮对话自动沉淀画像的高权重记忆。
6. 不做向量数据库画像存储。
7. 不做复杂用户分群、标签体系或 AB 实验系统。
8. 不做完整用户隐私管理后台。
9. 不做登录用户 ID 与匿名用户 ID 的合并。
10. 不把匿名用户 ID 作为安全身份凭证。

---

## 4. 核心概念

### 4.1 匿名用户 ID

由于当前项目没有登录系统，系统需要为用户生成匿名用户 ID，用于识别同一浏览器或设备上的用户。

示例：

```text
anonymous_user_id = anon_8f3a9c2e-xxxx-xxxx-xxxx
```

匿名用户 ID 的特性：

1. 首次访问时生成。
2. 保存在浏览器 `localStorage` 中。
3. 后续偏好保存、偏好读取和搜索请求都携带该 ID。
4. 后端使用该 ID 查询用户偏好。
5. 换浏览器、换设备、清除缓存后无法识别为同一用户。

本期采用前端生成匿名用户 ID。原因是当前没有登录系统，不需要服务端维护匿名会话，实现成本低，且可以满足同浏览器复用偏好的目标。

限制：

1. `anonymous_user_id` 可以被伪造，不作为登录态、权限凭证或真实用户身份。
2. 后端不能基于该 ID 授权敏感操作。
3. 本期不提供按用户批量查询偏好的能力。
4. 本期不提供用户列表、用户检索或用户管理接口。

### 4.2 用户偏好

用户偏好指用户主动在偏好页设置并保存的酒店推荐条件。本期数据模型命名为：

```text
HotelUserProfile
```

核心字段包括：

1. 预算范围
2. 装修风格偏好
3. 品牌偏好
4. 出行场景
5. 位置偏好
6. 设施偏好
7. OTA 平台偏好
8. 负向偏好

### 4.3 显式画像和隐式画像

本期只实现显式画像。

显式画像：

```text
用户主动在偏好页保存的内容
```

隐式画像：

```text
系统从用户搜索、点击、收藏、对话中推断出来的偏好
```

本期可以保留 `source` 字段，但默认只使用：

```text
explicit
```

---

## 5. 用户流程

### 5.1 首次访问

```text
用户首次打开网站
-> 前端检查本地是否存在 anonymous_user_id
-> 如果不存在，则生成新的 anonymous_user_id
-> 保存到 localStorage
-> 后续请求携带 anonymous_user_id
```

### 5.2 用户保存偏好

```text
用户进入偏好页
-> 前端读取 anonymous_user_id
-> 请求后端读取已有偏好
-> 如果已有偏好，则回填表单
-> 如果没有偏好，则展示默认表单值
-> 用户修改偏好
-> 点击保存
-> 前端提交偏好数据和 anonymous_user_id
-> 后端 upsert 到 MySQL
-> 返回保存成功和 updated_at
-> 前端展示保存成功和上次保存时间
```

### 5.3 用户搜索酒店

```text
用户输入搜索 query
-> 前端读取 anonymous_user_id
-> 前端携带 user_id 和 query 请求搜索接口
-> 后端根据 user_id 查询 user_preferences
-> 后端解析 query 得到 current_intent
-> 后端合并 current_intent、user_preferences 和 default_values
-> 后端记录每个字段来源 merge_sources
-> 使用 merged_intent 执行检索、筛选和排序
-> 返回推荐结果、推荐理由和 matched_factors
```

---

## 6. 合并规则

合并优先级如下：

```text
本次用户明确输入 > 用户手动保存的显式画像 > 系统默认值
```

本期只实现：

```text
current_query > explicit_user_profile > default
```

### 6.1 字段来源

合并结果需要记录每个字段的来源：

```text
current_query：来自本次搜索输入
user_profile：来自用户已保存的显式画像
default：来自系统默认值
```

示例：

```json
{
  "merged_intent": {
    "city": "杭州",
    "budget_min": 200,
    "budget_max": 800,
    "style_preference": "modern",
    "facility_preference": ["breakfast", "parking"]
  },
  "merge_sources": {
    "city": "current_query",
    "budget_min": "user_profile",
    "budget_max": "user_profile",
    "style_preference": "user_profile",
    "facility_preference": "user_profile"
  }
}
```

`merge_sources` 是本期推荐解释的关键依据。只有来源为 `user_profile` 的字段，才算“命中用户历史偏好”。来源为 `current_query` 的字段，应描述为“符合本次搜索条件”。

### 6.2 明确输入的定义

只有 query 解析器明确识别出的字段，才算 `current_query` 字段。模糊表达不应强行覆盖已保存画像。

示例：

```text
“杭州 1000以内酒店”明确覆盖 budget_max。
“杭州便宜一点的酒店”可以作为价格倾向，但不一定覆盖明确的 budget_min / budget_max。
“高端一点”可以作为排序倾向，但不一定覆盖已保存品牌偏好。
```

### 6.3 硬条件与软偏好

Phase J 旧字段可以继续存储，但 Phase K 必须同时考虑“字段类型”和“字段来源”。同一个字段不能仅因名称叫 `required_facilities` 就永久成为硬约束。

只有来源为 `current_query`、用户本轮明确表达且通过 Intent V3 强度校验的内容，才能编译为用户硬条件，例如：

```text
city
check_in
check_out
本轮明确“必须有电梯”的 required_facilities=elevator
本轮明确“不要公寓”的 excluded hotel_type=apartment
```

画像来源字段默认全部是软偏好：

```text
style_preference
brand_preference
scenario
location_preference
facility_preference
ota_preference
negative_preference
画像中的 required_facilities（迁移兼容字段）
budget_min / budget_max
```

规则：

- 历史 `negative_preference` 默认只降权，不能静默淘汰候选。
- 本轮用户明确“不要/排除”时，Intent V3 生成 `excluded`，再由强约束引擎过滤。
- 历史画像中的“必须有电梯”等旧数据，在本轮未确认时降级为 `preferred`，避免永久锁死候选。
- Phase J 不具备实时价格能力，画像预算只能用于需求表达和外部核价提示，不能证明某酒店满足价格硬约束。
- `merge_sources` 必须继续保留，供 Constraint Compiler 判断内容能否升级为硬约束。

### 6.4 示例一：本次搜索覆盖旧偏好

用户已保存偏好：

```text
预算：200-800
风格：现代简约
```

本次搜索：

```text
杭州 1000以内 日式温馨酒店
```

最终合并结果：

```text
地点：杭州
预算：<=1000
风格：日式温馨
```

字段来源：

```text
city：current_query
budget_max：current_query
style_preference：current_query
```

说明：

```text
本次搜索明确提供“1000以内”和“日式温馨”，因此覆盖旧画像中的预算和风格。
```

### 6.5 示例二：本次搜索缺失字段时使用画像

用户已保存偏好：

```text
预算：200-800
风格：现代简约
场景：休闲
```

本次搜索：

```text
杭州酒店
```

最终合并结果：

```text
地点：杭州
预算：200-800
风格：现代简约
场景：休闲
```

字段来源：

```text
city：current_query
budget_min：user_profile
budget_max：user_profile
style_preference：user_profile
scenario：user_profile
```

### 6.6 示例三：没有画像时使用默认值

用户没有保存偏好。

本次搜索：

```text
杭州酒店
```

最终合并结果：

```text
地点：杭州
预算：系统默认
风格：系统默认
场景：系统默认
```

字段来源：

```text
city：current_query
budget：default
style_preference：default
scenario：default
```

---

## 7. 数据模型设计

### 7.1 user_preferences 表

本期使用单表存储用户显式偏好。

```text
user_preferences
- id
- user_id
- budget_min
- budget_max
- style_preference
- brand_preference
- scenario
- location_preference
- facility_preference
- ota_preference
- negative_preference
- source
- created_at
- updated_at
```

字段说明：

| 字段 | 类型建议 | 说明 |
|---|---|---|
| id | BIGINT / INT | 主键 |
| user_id | VARCHAR(80) | 匿名用户 ID，例如 `anon_xxx` |
| budget_min | INT nullable | 最低预算 |
| budget_max | INT nullable | 最高预算 |
| style_preference | VARCHAR(64) nullable | 装修风格偏好 |
| brand_preference | JSON | 品牌偏好数组 |
| scenario | VARCHAR(64) nullable | 出行场景 |
| location_preference | JSON | 位置偏好数组 |
| facility_preference | JSON | 设施偏好数组 |
| ota_preference | JSON | OTA 平台偏好数组 |
| negative_preference | JSON | 不喜欢的条件数组 |
| source | VARCHAR(32) | 画像来源，默认 `explicit` |
| created_at | DATETIME | 创建时间 |
| updated_at | DATETIME | 更新时间 |

数组类字段本期建议使用 MySQL JSON 字段保存，不拆成关系表。后续如果需要复杂筛选、统计、画像后台或偏好枚举管理，再考虑拆分为多张表。

### 7.2 唯一约束

本期只支持显式画像，因此建议约束：

```text
UNIQUE KEY uniq_user_id (user_id)
```

如果后续同一用户需要同时保存 `explicit`、`inferred`、`mixed` 多种画像来源，可以演进为：

```text
UNIQUE KEY uniq_user_source (user_id, source)
```

### 7.3 保存语义

保存偏好使用 upsert 语义：

```text
如果 user_id 已存在偏好，则更新。
如果 user_id 不存在偏好，则创建。
```

每次保存成功都更新 `updated_at`。

### 7.4 source 字段

本期默认：

```text
explicit
```

预留值：

```text
explicit：用户手动设置
inferred：系统推断
mixed：混合来源
```

---

## 8. API 设计

### 8.1 获取用户偏好

```http
GET /api/users/{user_id}/preferences
```

请求示例：

```http
GET /api/users/anon_8f3a9c2e/preferences
```

存在偏好时返回：

```json
{
  "user_id": "anon_8f3a9c2e",
  "preferences": {
    "budget_min": 200,
    "budget_max": 800,
    "style_preference": "modern",
    "brand_preference": ["Atour", "Ji Hotel"],
    "scenario": "leisure",
    "location_preference": ["near_subway"],
    "facility_preference": ["breakfast", "parking"],
    "ota_preference": ["ctrip", "meituan"],
    "negative_preference": ["old_hotel", "no_window"],
    "source": "explicit",
    "updated_at": "2026-05-31T10:00:00Z"
  }
}
```

不存在偏好时返回：

```json
{
  "user_id": "anon_8f3a9c2e",
  "preferences": null
}
```

### 8.2 保存用户偏好

```http
PUT /api/users/{user_id}/preferences
```

请求示例：

```json
{
  "budget_min": 200,
  "budget_max": 800,
  "style_preference": "modern",
  "brand_preference": ["Atour", "Ji Hotel"],
  "scenario": "leisure",
  "location_preference": ["near_subway"],
  "facility_preference": ["breakfast", "parking"],
  "ota_preference": ["ctrip", "meituan"],
  "negative_preference": ["old_hotel", "no_window"]
}
```

返回示例：

```json
{
  "success": true,
  "message": "Preferences saved successfully",
  "updated_at": "2026-05-31T10:00:00Z"
}
```

### 8.3 清空用户偏好

```http
DELETE /api/users/{user_id}/preferences
```

返回示例：

```json
{
  "success": true,
  "message": "Preferences cleared successfully"
}
```

本期清空偏好采用物理删除。清空偏好不等于清空匿名用户 ID，前端可以继续保留 `anonymous_user_id`。

### 8.4 搜索酒店

```http
POST /api/search
```

请求示例：

```json
{
  "user_id": "anon_8f3a9c2e",
  "query": "杭州 1000以内 日式温馨酒店"
}
```

后端处理流程：

```text
1. 校验 user_id。
2. 根据 user_id 查询 user_preferences。
3. 解析 query 得到 current_intent。
4. 合并 current_intent、user_preferences 和 default_values。
5. 生成 merged_intent 和 merge_sources。
6. 使用 merged_intent 执行搜索。
7. 基于 merge_sources 和酒店字段生成 matched_factors。
8. 返回推荐结果和推荐理由。
```

返回示例：

```json
{
  "query": "杭州 1000以内 日式温馨酒店",
  "profile_used": true,
  "merged_intent": {
    "city": "杭州",
    "budget_max": 1000,
    "style_preference": "japanese_warm",
    "brand_preference": ["Atour"]
  },
  "merge_sources": {
    "city": "current_query",
    "budget_max": "current_query",
    "style_preference": "current_query",
    "brand_preference": "user_profile"
  },
  "results": [
    {
      "hotel_id": "hotel_001",
      "hotel_name": "杭州某某酒店",
      "price": 688,
      "style": "japanese_warm",
      "recommendation_reason": "符合你本次搜索的日式温馨风格，价格也在 1000 元以内；同时匹配你保存的品牌偏好。",
      "matched_factors": {
        "current_query": ["budget_max", "style_preference"],
        "user_profile": ["brand_preference"],
        "default": []
      }
    }
  ]
}
```

---

## 9. 前端设计

### 9.1 匿名用户 ID 生成

前端需要提供一个统一方法获取匿名用户 ID。

行为要求：

```text
1. 读取 localStorage 中的 anonymous_user_id。
2. 如果存在，则直接返回。
3. 如果不存在，则生成 anon_{uuid}。
4. 写入 localStorage。
5. 返回该 ID。
```

### 9.2 偏好页加载流程

```text
1. 调用匿名用户 ID 获取逻辑。
2. 调用 GET /api/users/{user_id}/preferences。
3. 如果存在偏好，回填表单。
4. 如果不存在偏好，使用默认表单值。
5. 如果读取失败，展示读取失败提示或保留默认表单值。
```

### 9.3 偏好页保存流程

```text
1. 从表单读取偏好数据。
2. 执行前端基础校验。
3. 调用 PUT /api/users/{user_id}/preferences。
4. 保存成功后展示成功提示。
5. 保存失败后展示“保存失败，请稍后重试”。
6. 保存成功后展示 updated_at 作为上次保存时间。
```

### 9.4 偏好页清空流程

```text
1. 用户点击清空偏好。
2. 前端调用 DELETE /api/users/{user_id}/preferences。
3. 清空成功后表单恢复默认值。
4. 下次搜索不再使用旧画像。
5. localStorage 中的 anonymous_user_id 可以保留。
```

### 9.5 搜索页流程

```text
1. 调用匿名用户 ID 获取逻辑。
2. 将 user_id 和 query 一起传给搜索接口。
3. 后端负责读取画像和合并搜索意图。
4. 前端展示搜索结果、推荐理由和命中因素。
```

---

## 10. 后端设计

### 10.1 PreferenceService

建议抽出服务层，不让搜索逻辑直接操作数据库。

服务能力：

```text
PreferenceService.get_preferences(user_id)
PreferenceService.update_preferences(user_id, preferences)
PreferenceService.clear_preferences(user_id)
```

职责：

1. 校验 `user_id` 格式。
2. 读取 MySQL 中的用户偏好。
3. 保存用户偏好并执行 upsert。
4. 清空用户偏好。
5. 对数据库异常进行日志记录和错误返回。

### 10.2 ProfileMergeService

建议单独封装画像与搜索意图的合并逻辑。

服务能力：

```text
ProfileMergeService.merge(current_intent, user_preferences, default_values)
```

输出：

```text
merged_intent
merge_sources
profile_used
```

合并规则：

```text
如果 current_intent 明确提供字段，使用 current_intent。
如果 current_intent 没有对应字段，且 user_preferences 有值，使用 user_preferences。
如果两者都没有，使用 default_values。
```

### 10.3 搜索主流程

```text
SearchRequest
-> 校验 user_id
-> parse query
-> get user_preferences by user_id
-> merge current_intent + user_preferences + default_values
-> search hotels
-> rank hotels
-> generate recommendation reasons
-> return results
```

---

## 11. 推荐解释

推荐解释需要区分“本次搜索条件命中”和“历史用户偏好命中”。

### 11.1 matched_factors 结构

推荐结果中建议返回：

```json
{
  "matched_factors": {
    "current_query": ["city", "budget_max", "style_preference"],
    "user_profile": ["brand_preference", "facility_preference"],
    "default": []
  }
}
```

### 11.2 展示文案原则

来源为 `current_query` 的字段：

```text
符合你本次搜索的“杭州、1000 元以内、日式温馨”。
```

来源为 `user_profile` 的字段：

```text
同时匹配你保存的“亚朵、含早餐、近地铁”偏好。
```

不应把本次搜索输入误说成用户历史偏好。例如用户本次搜索“日式温馨”，而历史画像是“现代简约”，推荐理由不应说“符合你保存的日式温馨偏好”。

### 11.3 字段文案映射

```text
budget_range -> 符合你的预算范围
style_preference -> 符合你的装修风格偏好
brand_preference -> 符合你的品牌偏好
scenario -> 符合你的出行场景
location_preference -> 符合你偏好的位置条件
facility_preference -> 符合你的设施偏好
ota_preference -> 符合你的 OTA 平台偏好
negative_preference -> 避开了你不喜欢的条件
```

---

## 12. 数据校验

### 12.1 user_id 校验

建议后端校验：

```text
user_id 必须以 anon_ 开头。
user_id 总长度不超过 80。
user_id 不允许包含姓名、手机号、邮箱等个人信息。
```

### 12.2 偏好字段校验

建议校验规则：

```text
budget_min >= 0
budget_max >= 0
budget_min <= budget_max
style_preference 最大长度 64
scenario 最大长度 64
brand_preference 最多 20 个
facility_preference 最多 50 个
location_preference 最多 50 个
ota_preference 最多 20 个
negative_preference 最多 50 个
单个偏好字符串最大长度 64
```

### 12.3 请求体大小限制

偏好保存接口需要限制请求体大小，避免写入过大的 JSON。

---

## 13. 错误处理

### 13.1 偏好保存失败

如果 MySQL 写入失败，前端必须明确提示：

```text
保存失败，请稍后重试
```

不能静默显示保存成功。

### 13.2 读取偏好失败

如果读取偏好失败，搜索流程可以继续，但需要降级为默认搜索。

处理方式：

```text
读取用户偏好失败
-> 记录 warning
-> 使用 current_intent + default_values 继续搜索
-> profile_used = false
-> profile_error = true
```

响应中可以包含：

```json
{
  "profile_used": false,
  "profile_error": true,
  "profile_error_message": "读取用户偏好失败，已使用默认条件搜索"
}
```

### 13.3 user_id 缺失

推荐处理方式：

```text
前端必须传 user_id。
后端校验 user_id。
缺失或格式非法时返回 400。
```

---

## 14. 安全与隐私

虽然本期没有登录系统，仍需要遵守以下原则：

1. 不要在 `user_id` 中包含用户姓名、手机号、邮箱等隐私信息。
2. 匿名用户 ID 应该使用随机 UUID。
3. `user_preferences` 中不要存储敏感个人信息。
4. 前端需要提供“清空偏好”入口。
5. 后端不提供用户列表、批量查询、管理后台等能力。
6. 后续如果接入登录系统，需要设计匿名用户画像和登录用户画像的合并规则。

---

## 15. 验收标准

### 15.1 保存后刷新仍存在

```text
用户保存偏好
-> 刷新页面
-> 再次进入偏好页
-> 表单可以回填之前保存的偏好
```

### 15.2 搜索时使用画像

```text
用户保存预算 200-800
-> 用户搜索“杭州酒店”
-> 系统自动使用预算 200-800 参与推荐
-> merge_sources 中 budget_min / budget_max 来源为 user_profile
```

### 15.3 本次搜索覆盖旧画像

```text
用户保存预算 200-800
-> 用户搜索“杭州 1000 以内酒店”
-> 系统使用 1000 以内，而不是强制使用 200-800
-> merge_sources 中 budget_max 来源为 current_query
```

### 15.4 换匿名用户 ID 后不能读取旧画像

```text
用户 A 保存偏好
-> 清空 localStorage 或换浏览器
-> 生成新的 anonymous_user_id
-> 系统不能读取用户 A 的偏好
```

### 15.5 数据库不可用时保存失败

```text
MySQL 不可用
-> 用户点击保存偏好
-> 前端显示保存失败
-> 不能显示保存成功
```

### 15.6 推荐理由能体现画像命中

```text
用户保存风格偏好为现代简约
-> 搜索“杭州酒店”
-> 推荐结果中可以说明某些结果符合保存的现代简约风格偏好
-> matched_factors.user_profile 包含 style_preference
```

### 15.7 推荐理由不混淆本次搜索和历史画像

```text
用户保存风格偏好为现代简约
-> 用户搜索“杭州 日式温馨酒店”
-> 推荐理由应说明“符合本次搜索的日式温馨”
-> 不应说明“符合你保存的日式温馨偏好”
```

### 15.8 清空偏好后不再使用旧画像

```text
用户保存偏好
-> 用户点击清空偏好
-> 偏好页恢复默认表单
-> 下次搜索不再使用旧画像
-> anonymous_user_id 可以继续保留
```

---

## 16. 实施优先级

### 16.1 P0：完成最小闭环

1. 前端生成并持久化 `anonymous_user_id`。
2. 偏好页读取、保存 `user_preferences`。
3. 搜索请求携带 `anonymous_user_id`。
4. 后端搜索前读取 `user_preferences`。
5. `current_intent` 与 `user_preferences` 合并。
6. 推荐结果返回 `merged_intent`、`merge_sources` 和 `profile_used`。

### 16.2 P1：优化用户体验

1. 保存失败明确提示。
2. 增加清空偏好按钮。
3. 展示上次保存时间。
4. 推荐结果展示命中偏好。
5. 推荐理由区分本次搜索命中和历史画像命中。

### 16.3 P2：画像系统化

1. 抽象 `PreferenceService`。
2. 抽象 `ProfileMergeService`。
3. 增加 `user_profile_events`。
4. 支持显式画像和隐式画像区分。
5. 预留登录用户 ID 与匿名用户 ID 合并能力。

---

## 17. 已知限制

1. `anonymous_user_id` 可被伪造，不作为安全身份。
2. 不支持跨设备同步。
3. 不支持偏好历史版本。
4. 不支持用户主动导出画像。
5. 不支持复杂隐式画像推断。
6. 不支持多用户共享同一浏览器时的画像隔离。
7. 清除浏览器缓存后，旧画像无法自动找回。

---

## 18. 后续演进方向

后续如果需要更完整的用户画像系统，可以继续扩展：

1. 登录系统接入后，将 `anonymous_user_id` 绑定到真实 `user_id`。
2. 支持跨设备读取用户画像。
3. 增加用户点击、收藏、停留等行为数据。
4. 从行为中低权重推断隐式偏好。
5. 让用户确认是否保存系统推断出的偏好。
6. 引入 Redis 缓存提高读取速度。
7. 引入向量数据库支持语义画像。
8. 增加画像管理后台，支持查看、编辑、删除画像。
9. 增加画像版本控制和审计记录。
10. 对推荐结果进行 AB 测试，验证画像对推荐质量的提升。

---

## 19. 总结

本期不建设完整用户画像系统，只完成用户显式偏好的最小闭环。

核心链路：

```text
前端生成 anonymous_user_id
-> 偏好页基于 anonymous_user_id 读取/保存显式画像
-> 搜索请求携带 anonymous_user_id
-> 后端读取显式画像
-> query 解析得到 current_intent
-> 按字段合并 current_intent、user_preferences、default_values
-> 记录每个字段来源 merge_sources
-> 使用 merged_intent 检索、筛选、排序
-> 返回结果、推荐理由、matched_factors
```

最关键的设计点是 `merge_sources`。它可以让系统明确知道每个推荐条件来自本次搜索、用户历史偏好还是系统默认值，从而让推荐排序、推荐解释和验收测试都更准确。

---

## 20. Phase K 兼容测试与验收补充

### 20.1 必测场景

1. 画像保存“喜欢亚朵”，本轮搜索未提品牌：作为软偏好参与匹配。
2. 画像保存“喜欢亚朵”，本轮明确“不要亚朵”：本轮排除优先，画像值不得补回。
3. 画像旧字段 `required_facilities=[elevator]`，本轮只说“南昌酒店”：电梯只能是软偏好。
4. 同一场景本轮明确“必须有电梯”：Intent V3 生成当前强约束。
5. 画像预算 200–300：价格能力关闭时不能显示候选“已满足预算”。
6. `UNSET budget` 后，ProfileMergeService 不得在同一轮又从画像恢复预算。
7. `RESET_CONTEXT` 清除 session intent，但不物理删除用户画像；下一次新搜索仍可读取画像软偏好。
8. 画像读取失败：搜索可降级，但不得把空画像解释成用户没有偏好。

### 20.2 属性约束

- 任何 `source=explicit_user_profile` 的内容默认 `strength=preferred`。
- 本轮 `UNSET/REMOVE/EXCLUDED` 优先于画像值。
- 清空画像后，后续请求不得再出现 `source=user_profile`。
- 换匿名用户 ID 后，旧画像内容不得进入 Intent V3 或 ConstraintSet。
- 推荐解释必须区分“符合本次要求”和“符合你保存的偏好”。

### 20.3 计划测试文件

```text
tests/contract/test_profile_intent_v3_contract.py
tests/integration/test_profile_constraint_precedence.py
tests/property/test_profile_never_escalates_to_hard.py
tests/golden/test_profile_phase_k_explanations.py
```

### 20.4 Phase K 门禁

| 指标 | 门槛 |
|---|---:|
| profile 自动升级为 hard/excluded | `0` |
| 本轮撤销后画像错误回填 | `0` |
| 跨 anonymous_user_id 泄漏 | `0` |
| merge source 错标 | `0`（Golden 集） |
