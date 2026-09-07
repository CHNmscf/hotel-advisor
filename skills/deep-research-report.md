# 通过 Search API 批量构建酒店评价证据库的 DEV_SPEC

> 状态：Active，2026-08-18 增补“事件时间与动态评分数据契约”  
> 下游规格：[酒店动态信誉与可恢复评分](./dynamic_hotel_reputation_spec.md)  
> 本文中的 `confidence/review_confidence` 表示数据可信程度，不表示酒店质量高低或个性化推荐正确率。

## Executive Summary

我将把“酒店评论数据”重新定义为“酒店评价证据数据”。这意味着我不会把系统设计成批量搬运 OTA 原始评论全文的仓库，而会把它设计成一个**可追溯、可清洗、可抽样、可审计**的证据管道：先通过 Search API、公开攻略、用户上传、人工核验和授权数据形成候选证据，再经过 LLM 提炼与人工抽查，最终入向量库供离线构建与在线 RAG 检索使用。这样做的核心原因有三点：一是 Google 官方的 Custom Search JSON API 已不再向新客户开放，现有客户也要在 2027 年前迁移，因此我必须从架构上做搜索提供方抽象；二是主流平台的服务条款普遍对未授权复制、抓取、机器人访问和批量利用内容设置限制；三是 RAG 更适合消费“短而准的证据块”，而不是长而杂的原始评论堆。citeturn8view0turn6view2turn5view0turn10view0turn10view1

我将采用“两阶段证据路线”。离线阶段，我会按城市、商圈、酒店分层，使用 Search API 批量发现候选内容，并让 LLM 把公开摘要、攻略片段、人工核验结论整理成统一的 `evidence_card`；在线阶段，我只做小规模、高选择性的召回：先 dense，再 BM25，再 RRF 融合，再 rerank，最后把 5 条左右高质量证据交给回答模型。RRF 作为无监督融合方法、BM25 作为经典关键词匹配方法，都有成熟的信息检索研究基础；百炼当前也提供面向 RAG 的文本排序 API，可直接用于二阶段精排。citeturn10view0turn10view1turn14view1

我将把**合规边界**写进系统规则，而不是留给实现阶段临时判断。默认规则是：**禁止批量爬取 OTA 原始评论全文；禁止绕过登录、验证码、接口签名或反爬机制；所有可入库证据必须保留 `source_url` 和 `source_decl`；用户上传数据必须附带来源声明与使用声明；人工核验只允许产出“研究者总结”，不允许直接复制成长原文。**这一边界并不是法律意见，而是我给工程团队设定的保守、可执行的产品规则。美团用户协议明确禁止未经书面同意，以机器人、蜘蛛、抓取、监视等方式使用、复制或汇编平台内容；携程服务协议也明确表示站内商业信息受版权与财产所有权法律保护，未经授权不得复制、再造或创作衍生内容。citeturn6view2turn5view0

我会把**搜索源、证据标准化、质量打分、审计追踪**做成可配置子系统，而不是把它们埋进 Prompt 里。搜索接口层将抽象为 provider adapter；向量层将以 Chroma 存储 `documents`、`embeddings` 和 `metadatas`，并用 `where` / `where_document` 做精确过滤；长文本切分会采用 `RecursiveCharacterTextSplitter`，对中文额外加入 `。`、`，`、`、` 等分隔符，避免把汉字语义切碎；向量模型默认兼容现有方案使用 `text-embedding-v3`，但我会在规范里为未来切换到官方更推荐、且更适合大批量离线处理的 `text-embedding-v4 + Batch` 预留参数位。citeturn8view3turn12search0turn12search4turn9view1turn15view0turn15view3

## 目标范围与术语

**我这份规范的目标**，是为“通过 Search API 批量筛选并提取酒店评价证据，供离线入库与在线 RAG 检索使用”这一子系统提供统一的工程约束、数据约束和运营约束。我关心的是：我如何拿到一批**可用、干净、可追溯**的评价证据；我如何把它们从搜索结果、公开攻略、用户上传或人工核验中整理成结构化对象；我如何评估这些对象的质量与置信度；以及我如何把这些对象喂给检索与回答链路，而不是让 LLM 直接面对一堆杂乱原文。citeturn8view0turn8view3turn12search0

**我这份规范的范围**，只覆盖“评价证据数据层”与“评价证据检索层”。它负责给动态信誉模块提供可追溯、带事件时间的事实输入，但不直接计算酒店质量分、恢复幅度或个性化推荐置信度。它不覆盖 OTA 下单、支付或交易闭环；不覆盖绕过反爬的数据采集；不覆盖图像审美模型与价格预测模型；也不覆盖法律意见输出。我允许这个子系统与更大的酒店推荐系统协同，但不要求它依赖任何单一搜索厂商或单一 OTA 平台。Google 官方已经说明 Custom Search JSON API 不再向新客户开放，所以我必须把 provider 抽象当作一等公民，而不能把系统绑死在单一接口上。citeturn8view0

我在本文中使用如下术语：

| 术语 | 我在本文中的定义 |
|---|---|
| Search API | 我通过官方或商业搜索接口获取公开网页/地图/聚合结果的统一入口，不等于 OTA 评论原始接口 |
| 原始候选片段 | 我从 Search API、公开攻略、用户上传或人工核验得到、尚未结构化的文本片段 |
| 评价证据卡 | 我最终入库的最小业务单元，通常是 1 条短摘要或 1 条经清洗的可追溯片段 |
| `source_url` | 我用于追溯证据来源的原始地址、上传引用地址或归档地址 |
| `source_decl` | 我对来源性质的文字声明，例如“由 Search API 摘要提炼，非 OTA 原始评论全文” |
| `canonical_hash` | 我对标准化文本生成的哈希，用于近重复控制 |
| `confidence` | 单条证据的可信度分数，范围为 0 到 1 |
| `review_confidence` | 某家酒店在评价维度上的总体置信度，范围为 0 到 1 |
| `event_time` | 评论描述的住宿或事件发生时间；与采集时间严格分离 |
| `event_time_precision` | 事件时间精度：`exact/day/month/quarter/range/unknown` |
| `time_confidence` | 时间解析可信度，范围 0 到 1；未知时间不能伪装成近期事件 |
| `risk_flags` | 我对风险、陈旧、重复、刷评嫌疑、来源单一等问题的标签集合 |
| 软过期 | 数据仍可留存，但默认不优先参与回答 |
| 硬过期 | 数据默认不参与在线检索，除非人工复核后重新激活 |

## 数据来源分层与合规边界

我会把数据来源分成五层，并明确每一层允许进入系统的粒度、默认用途和优先级。这里的“层”不是技术层，而是**治理层**：它决定我能收什么、存什么、如何声明来源，以及对结果的信任程度。

| 来源层 | 我允许的入库形态 | 我默认的用途 | 我给出的初始可信度基线 |
|---|---|---|---|
| Search API | 搜索摘要、公开结果片段、页面标题、公开评分线索、公开酒店链接 | 冷启动发现、召回候选、证据补充 | 0.70 |
| 公开攻略 | 攻略摘要、住宿经验、公开测评提炼 | 场景化补充、维度扩展 | 0.60 |
| 用户上传 | CSV、Excel、TXT、Markdown、JSONL 中的结构化或半结构化文本 | 企业反馈、私有样本、可控高质量数据 | 0.80 起，前提是完整声明 |
| 人工核验 | 研究者总结、核验结论、短摘要 | 样本增强、疑难酒店核对、负面点核实 | 0.75 |
| 授权数据 | 合同许可的原始结构化字段或派生字段 | 长期生产源、规模化扩展 | 0.95 |

Search API 层是我当前阶段的主入口，但它必须做成**可替换的 provider adapter**。如果我使用 Google 官方接口，我必须意识到 Custom Search JSON API 已不再向新客户开放，而且现有客户也需要迁移；如果我使用 SerpApi 一类商业适配层，我可以获得 Google、Google Maps、Baidu 等多搜索引擎能力，但我仍然要受制于订阅计划吞吐限制，并且应当把请求均匀分散到每个小时内。SerpApi 官方还提供 Search Archive API，可在搜索完成后最多保存 31 天的 JSON 或 HTML 结果，这对我做审计与问题回溯很有用。citeturn8view0turn8view5turn8view6turn13view0

我不会把“人工登录 OTA 看评论”定义成“合法的批量抓取方法”。在我的规范里，人工核验只是一种**研究活动**：我可以阅读公开或我有权访问的页面，形成我自己的摘要结论，但我不会把它升级成“批量复制原评论全文”的生产流程。平台条款已经足够说明我应采取保守策略：美团禁止未经书面同意通过机器人、蜘蛛、抓取、监视等方式使用、复制、链接、转载、汇编、发表或抓取内容，也禁止刷单、刷信誉等干预评价行为；携程则明确说明站内商业信息受版权和财产所有权保护，未经授权不得复制、再造或创作衍生内容。基于这些公开条款，我会把“禁止批量爬取 OTA 原文评论”写成强规则，而不是建议项。citeturn6view2turn5view0

我对合规边界的具体规定如下：

| 规则 | 我允许 | 我禁止 |
|---|---|---|
| 页面访问 | 通过 Search API 获取公开结果；人工查看公开页面；用户上传其有权使用的数据 | 绕过登录、验证码、签名、接口限制、反爬机制 |
| 文本入库 | 证据摘要、短片段、结构化字段、研究者结论 | 批量保存 OTA 原始评论全文 |
| 来源追溯 | 必须保存 `source_url`、`source_platform`、`source_decl` | “只存结论不存来源” |
| 用户上传 | 允许，但必须带来源声明与使用声明 | 无来源文件直接混入生产库 |
| 人工核验 | 允许形成我自己的总结 | 允许成为规模化搬运原文的通道 |
| 输出给用户 | 允许输出总结与证据引用 | 输出长段未经授权原文拼接 |

我要求每条入库证据至少带一条清晰的来源声明。推荐写法如下：

```text
source_decl 示例
- 由 Search API 公开摘要提炼，非 OTA 原始评论全文
- 由公开攻略页面总结提炼，保留原链接用于追溯
- 由用户上传文件提供，上传人声明拥有使用权
- 由人工核验公开页面后总结，非原文转载
- 由授权数据源按合同提供
```

## 数据模型与采集清洗规范

我把**评价证据卡**作为入库最小单元，而不是把“整页搜索结果”或“整条长评论”作为入库单元。这样做的好处是：我的 RAG 检索目标更清晰，我的置信度评估更细粒度，我的去重和抽样也更可控。Chroma 的集合天然支持同时存储 `documents`、`embeddings` 和 `metadatas`，并允许按元数据做 `where` 过滤，这正适合我把“文本内容”和“治理元数据”一起存下来。citeturn8view3turn12search0turn12search2

我定义如下统一数据模型：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `evidence_id` | string | 是 | 全局唯一 ID，推荐 UUID |
| `hotel_uid` | string | 是 | 酒店统一主键，来源于规范化酒店名+地址哈希 |
| `hotel_name` | string | 是 | 酒店展示名 |
| `hotel_address` | string | 是 | 地址原文或标准化地址 |
| `city` | string | 是 | 城市 |
| `district` | string | 是 | 商圈/片区 |
| `source_tier` | enum | 是 | `search_api/public_guide/user_upload/manual_verification/licensed` |
| `source_platform` | string | 是 | 如 `google_search`、`serpapi_google_maps`、`public_blog`、`upload_csv` |
| `source_url` | string | 是 | 原始链接、上传引用地址或归档地址 |
| `source_decl` | string | 是 | 来源性质声明 |
| `search_archive_ref` | string | 否 | 搜索供应商归档 ID |
| `collected_at` | datetime | 是 | 采集时间 |
| `review_time_hint` | string | 否 | 如“近90天”“未知”“2025Q4” |
| `event_time` | datetime | 否 | 评论所描述事件的归一化时间；未知时为空 |
| `event_time_precision` | enum | 是 | `exact/day/month/quarter/range/unknown` |
| `time_confidence` | float | 是 | 时间解析可信度，0–1 |
| `evidence_text` | string | 是 | 证据正文；优先为摘要，不优先存长原文 |
| `dimension` | array<string> | 是 | `location/service/hygiene/facility/noise/breakfast/value/traffic/family/business` |
| `sentiment` | enum | 是 | `positive/negative/mixed/neutral` |
| `sentiment_score` | float | 是 | 归一化方向和强度，-1 到 1 |
| `severity` | float | 是 | 问题或优点的重要程度，0–1 |
| `identity_confidence` | float | 是 | 证据属于该酒店实体的可信度，0–1 |
| `anti_spam_score` | float | 是 | 非刷评、非模板化可信度，0–1 |
| `confidence` | float | 是 | 0-1 |
| `risk_flags` | array<string> | 否 | 风险标签集合 |
| `is_summary` | bool | 是 | 是否为人工或 LLM 摘要 |
| `language` | string | 否 | 语言标识 |
| `raw_hash` | string | 否 | 原始文本哈希 |
| `canonical_hash` | string | 是 | 规范化文本哈希 |
| `prompt_version` | string | 否 | 生成该证据的 Prompt 版本 |
| `operator_id` | string | 否 | 人工操作者或审核者 |

我建议的单条样例结构如下：

```json
{
  "evidence_id": "evd_01JX8N9K4S7P2A",
  "hotel_uid": "hotel_sh_xh_4f83af",
  "hotel_name": "杭州西湖某酒店",
  "hotel_address": "杭州市上城区……",
  "city": "杭州",
  "district": "西湖商圈",
  "source_tier": "search_api",
  "source_platform": "serpapi_google_search",
  "source_url": "https://example.com/result/123",
  "source_decl": "由 Search API 公开摘要提炼，非 OTA 原始评论全文",
  "search_archive_ref": "serp_abc123",
  "collected_at": "2026-05-20T10:30:00+08:00",
  "review_time_hint": "近一年",
  "event_time": "2026-03-31T12:00:00+08:00",
  "event_time_precision": "quarter",
  "time_confidence": 0.65,
  "evidence_text": "多处公开信息提到该酒店步行到西湖较方便，但节假日周边打车较慢。",
  "dimension": ["location", "traffic"],
  "sentiment": "mixed",
  "sentiment_score": 0.1,
  "severity": 0.4,
  "identity_confidence": 0.96,
  "anti_spam_score": 0.88,
  "confidence": 0.76,
  "risk_flags": [],
  "is_summary": true,
  "language": "zh-CN",
  "raw_hash": "sha256:...",
  "canonical_hash": "sha256:...",
  "prompt_version": "extract_v1.2",
  "operator_id": "system"
}
```

我会把采集策略做成**城市/商圈/酒店**三级分层，而不是全国一次性铺开。当前 Phase J MVP 固定为南昌 1 个城市、3 到 5 个核心商圈、合计 60 到 100 家酒店。默认情况下，我对每家酒店先看 20 到 50 条候选片段，再入库 10 到 30 条评价证据；热门酒店可以扩到 30 到 50 条，长尾酒店允许低于 10 条，但必须把 `review_confidence` 打低。这里的数值是我给工程团队的**默认阈值**，不是外部平台或论文强制要求。

| 层级 | 默认范围 | 说明 |
|---|---:|---|
| 城市数 | 1（南昌） | 当前发布样板，不做全国铺开 |
| 商圈数 | 3–5 | 只做南昌核心需求区 |
| 酒店总数 | 60–100 | 兼顾连锁、单体、新酒店和改善中酒店 |
| 候选片段查看量/酒店 | 20–50 | Search API + 公开攻略 + 核验摘要 |
| 证据入库量/酒店 | 10–30 | 热门酒店可上调至 50 |
| 在线最终喂给 LLM 的证据数/酒店 | 5 | 控制上下文与延迟 |

我会使用统一的关键词模板做批量搜索，并区分“发现型查询”和“维度型查询”。搜索接口本身支持 JSON/REST 返回结果；如果我使用 Google 官方接口，需要配置可编程搜索引擎与 API Key；如果我使用 SerpApi，则应按计划吞吐限制设置节流。citeturn8view0turn8view5

| 模板类型 | 模板示例 |
|---|---|
| 发现型 | `{城市} {商圈} 酒店 推荐` |
| 品牌型 | `{酒店名} 评价` |
| 负面型 | `{酒店名} 差评` |
| 清洁型 | `{酒店名} 卫生` |
| 位置型 | `{酒店名} 位置` |
| 服务型 | `{酒店名} 服务` |
| 噪音型 | `{酒店名} 隔音` |
| 早餐型 | `{酒店名} 早餐` |
| 家庭型 | `{酒店名} 亲子` |
| 商务型 | `{酒店名} 商务 出差` |

我的并发与频率控制原则如下：全局采用“provider semaphore + city semaphore + exponential backoff”。默认 `provider_concurrency=3`、`city_concurrency=2`、`max_retry=3`、`base_backoff_ms=800`、`jitter=0.2`。如果接入 SerpApi，我会根据套餐吞吐把请求均匀分散到每小时，并保存 `search_metadata.id` 或等价归档引用；如果接入 Google 官方接口，我会基于 API 仪表盘和告警机制监控剩余额度和异常状态。SerpApi 官方建议把请求均匀分散到每小时；Google 官方也说明可通过 Cloud Platform Console 与 Google Cloud Operations 做 API 监控与告警。citeturn8view5turn13view0turn8view0

我定义如下清洗规则。为了减少重复和垃圾证据，我会先做标准化，再做过滤，再做去重，最后做同义合并。

| 清洗环节 | 我执行的规则 |
|---|---|
| 文本标准化 | 去 HTML、去多余空格、统一全半角、统一酒店别名、统一常见房型简称 |
| 短评过滤 | 少于 12 个汉字且不包含明确维度词的片段默认丢弃 |
| 广告过滤 | 含联系方式、优惠券、加微信、代理推广、引流等文本默认丢弃 |
| 模板过滤 | 高重复模板句、过度泛化句如“很好不错推荐”默认降权或丢弃 |
| 精确去重 | `raw_hash` 相同直接去重 |
| 规范化去重 | `canonical_hash` 相同直接去重 |
| 近重复去重 | 语义或字符相似度高于阈值时保留信息量更高的一条 |
| 同义合并 | “离地铁近/交通方便”归并到 `traffic_positive`；“隔音差/吵/噪音大”归并到 `noise_negative` |
| 来源校验 | 缺 `source_url` 或 `source_decl` 的片段不准入库 |
| 可解释性校验 | 只有结论、没有维度、没有上下文的片段降权 |

我不会用“随机抽样”解决评论过多问题，而会用**分层采样**。其目标不是“看起来平均”，而是“能支持后续判断”。BM25 擅长关键词精确匹配，dense 检索擅长语义相近匹配，RRF 则适合把不同排序信号做无监督融合；因此我希望离线库本身就包含足够多样的维度样本，而不是只保留一边倒的正面短评。citeturn10view1turn10view0

| 采样维度 | 我给出的默认配额 |
|---|---|
| 时间 | 近 90 天不少于 40%，90–365 天不超过 40%，超过 365 天不超过 20% |
| 情绪 | 正向 40–50%，负向 25–35%，中性/混合 15–25% |
| 维度 | `location/service/hygiene/facility/noise/breakfast` 六大维度必须都有覆盖 |
| 来源 | 任一单一来源不超过 70% |
| 信息密度 | 叙述具体、带原因、带场景的片段优先；空泛短句后移 |
| 可信度 | 低 `confidence` 证据最多保留 20%，只作补充不作主证据 |

## LLM 协助与入库检索规范

我会使用 LLM 做**提炼、分类、去重建议和结构化输出**，但我不会让 LLM 充当“合法性洗白器”或“自动搬运器”。也就是说，LLM 的职责是把候选材料整理成证据卡，而不是把平台原文评论改写一下就算合规。我要求所有 LLM 输出都必须保留来源字段，并且默认输出摘要式 `evidence_text`，而不是长段原文复写。

我给 LLM 的标准提取 Prompt 模板如下：

```text
你是酒店评价证据清洗助手。
任务：把输入材料整理成“酒店评价证据卡”，用于离线入库与在线 RAG。
强约束：
1. 不要长段复制原文，不要拼接未经处理的评论全文。
2. 每条证据必须保留 hotel_name、source_platform、source_url、source_decl。
3. evidence_text 必须是总结性表达，长度建议 25~90 个汉字。
4. dimension 必须只从以下集合中选择：location/service/hygiene/facility/noise/breakfast/value/traffic/family/business。
5. sentiment 只能输出 positive/negative/mixed/neutral。
6. 遇到广告、引流、模板化短句、无来源内容时，直接丢弃或标记低 confidence。
7. 必须保留正面与负面信息，不能只抽好评。
8. 不允许凭空补事实；不确定就降低 confidence，并添加 risk_flags。

输出格式：JSON 数组。
```

我要求 LLM 输出满足如下约束：必须是严格 JSON；必须可解析；必须包含 `source_url`、`source_decl`、`dimension`、`sentiment`、`confidence`；默认 `is_summary=true`。如果输出无法解析，整批退回重试；如果连续两次失败，则进入人工审核队列。

我采用如下人工抽查机制，而不是全自动放行：

| 场景 | 我要求的抽查比例 |
|---|---:|
| 新 Prompt 上线前 50 家酒店 | 100% |
| 新数据源接入的前 30 天 | 50% |
| 稳态运行 | 10% 随机抽查 + 100% 命中 `risk_flags` 的样本 |
| 供应商变更、模型升级、规则升级 | 重新进入 100% 影子抽查期 |

我对质量与置信度做两级评分：**证据级 confidence** 和 **酒店级 review_confidence**。我不会把平台平均分直接当成 `review_score`，我会把“证据强度”和“风险”单独建模。平台本身也对刷单、刷信誉等行为有禁止性条款，因此我会显式构造反操纵信号。citeturn6view2

我定义证据级置信度为：

```text
confidence
= 0.25 * source_reliability
+ 0.20 * recency_score
+ 0.15 * detail_score
+ 0.15 * cross_source_score
+ 0.15 * anti_spam_score
+ 0.10 * metadata_complete_score
```

我建议如下基线：

- `source_reliability`：授权数据 0.95；用户上传且声明完整 0.85；Search API 0.70；人工核验摘要 0.75；公开攻略 0.60  
- `recency_score`：优先按 `event_time` 计算，近 90 天 1.0；90–365 天 0.8；超过 365 天 0.5；未知 0.4。`collected_at` 只能用于判断数据管道是否需要刷新，不能证明评论内容是近期发生的  
- `detail_score`：是否明确指出维度、感受原因、适用场景、房型或时间线  
- `cross_source_score`：同酒店同维度在多个来源相互印证则加分  
- `anti_spam_score`：疑似模板、刷评痕迹、极端情绪无细节时扣分  
- `metadata_complete_score`：来源、时间、酒店标识是否完整

我定义酒店级 `review_confidence` 为：

```text
review_confidence
= 0.35 * avg_top_evidence_confidence
+ 0.20 * evidence_count_score
+ 0.15 * source_diversity_score
+ 0.15 * recency_coverage_score
+ 0.15 * (1 - spam_ratio)
```

### 动态信誉下游数据契约（本轮优化）

证据库只判断“这条证据是否值得信任”，不直接判断“酒店最终该得多少分”。为了支持酒店问题随时间变化、改善后可以恢复，下游动态信誉模块必须拿到真实事件时间与强度，而不是把 `collected_at` 当作评论发生时间。

时间处理顺序如下：

1. 原始数据有精确评论日期时，写入 `event_time` 并标记对应精度。
2. 只有“近 90 天”“2025 年第四季度”等线索时，保留 `review_time_hint`，将区间中点写入 `event_time`，同时降低 `time_confidence`。
3. 完全没有时间线索时，`event_time=null`、`event_time_precision=unknown`、`time_confidence<=0.3`。
4. 禁止使用 `collected_at` 静默补充 `event_time`；未知时间证据不能单独触发“近期恶化”或“已经改善”。
5. LLM 可以抽取时间、情绪与严重度，但必须经过枚举、数值范围和来源文本一致性校验；无法确定时选择未知或中性值，而不是猜测。

下游使用约束：

| 字段 | 证据管道职责 | 动态信誉职责 |
|---|---|---|
| `confidence` | 计算单条证据可信程度 | 作为有效权重的一部分 |
| `review_confidence` | 汇总酒店评价数据的充分性 | 作为酒店质量置信度输入，不当作质量分 |
| `event_time/time_confidence` | 解析、校验和保存 | 计算维度化时间衰减 |
| `sentiment_score/severity` | 从证据中结构化并校验 | 计算正负影响和严重风险闸门 |
| `identity_confidence/anti_spam_score` | 实体匹配、去重和反操纵 | 降低串店或刷评证据权重 |

完整动态评分、趋势窗口和恢复限速见 [酒店动态信誉与可恢复评分 Spec](./dynamic_hotel_reputation_spec.md)。该分层保证未来调整评分公式时不需要重写原始证据，也不会把“资料少”错误解释成“酒店差”。

我要求系统支持以下 `risk_flags`，并且把它们作为回答阶段的解释材料：

| `risk_flag` | 触发条件 |
|---|---|
| `source_missing_url` | 缺失来源链接 |
| `source_single_platform` | 某酒店证据 80% 以上来自同一平台 |
| `evidence_count_low` | 有效证据少于 8 条 |
| `stale_data` | 近 365 天内证据比例不足 |
| `suspected_template` | 高相似短句占比过高 |
| `recent_negative_spike` | 近 90 天负面占比明显高于历史 |
| `conflicting_evidence` | 同维度正负结论冲突明显 |
| `manual_only` | 主要依赖人工核验，缺少独立来源印证 |
| `upload_unverified` | 来自用户上传但无充分声明或证据链 |

我的入库流程分三类文本处理。短证据卡通常**不再切分**；中长攻略文档按段切成小块；真正用于 RAG 的永远是“适合排序的小片段”。LangChain 官方把 `RecursiveCharacterTextSplitter` 作为通用文本推荐切分器；针对中文等无显式词边界语言，官方建议加入中文句号、逗号和顿号等分隔符，以降低切碎语义的概率。citeturn9view1

我的默认入库参数如下：

| 参数 | 默认值 | 说明 |
|---|---:|---|
| `chunk_size` | 380 字符 | 仅用于中长文档；短证据卡不切 |
| `chunk_overlap` | 60 字符 | 保留上下文 |
| `splitter` | `RecursiveCharacterTextSplitter` | 中文额外分隔符 `。` `，` `、` |
| `embedding_model` | `text-embedding-v3` 1024 维 | 兼容现有方案 |
| `embedding_upgrade_path` | `text-embedding-v4` 1024 维 | 新环境优先，便于大批量离线 Batch |
| `embedding_output_type` | `dense` | 首版采用外置 BM25，不先启用稀疏向量 |
| `vector_store` | Chroma | 使用 `documents + embeddings + metadatas` |
| `where_filter` | 开启 | 用 `hotel_uid/city/dimension/source_tier` 精确过滤 |

阿里云官方当前对纯文本与大规模非实时处理更推荐 `text-embedding-v4` 并结合 Batch；同时，`text-embedding-v3/v4` 都支持可变维度，且 `v3/v4` 还支持输出 `dense`、`sparse` 与 `dense&sparse` 三种向量类型，其中 `dense&sparse` 适合高质量生产级混合检索，但会增加存储与系统复杂度。因此我在首版保持 `dense + 外置 BM25` 的简单架构，而不是一开始就把稀疏向量和稠密向量耦合到同一模型输出里。citeturn15view3turn15view0

我的向量库 schema 设计如下：

| 集合名 | 文档内容 | 关键元数据 |
|---|---|---|
| `hotel_review_evidence` | 单条评价证据卡或其短切片 | `hotel_uid`, `city`, `district`, `dimension`, `sentiment`, `confidence`, `source_tier`, `source_platform`, `source_url`, `canonical_hash`, `collected_at` |
| `travel_guide_evidence` | 景区/商圈/住宿攻略切片 | `city`, `district`, `travel_scene`, `source_url`, `source_tier`, `confidence` |
| `audit_shadow_corpus` | 调试与重跑用影子样本 | `run_id`, `provider`, `prompt_version`, `qa_status` |

Chroma 文档明确说明集合是存储 embeddings、documents 和附加元数据的地方，并支持通过 `where` 与 `where_document` 过滤结果。我会强制所有查询都带至少一个结构性过滤器，例如 `hotel_uid` 或 `city + district`，避免把全城酒店的噪声一并召回。citeturn12search1turn12search0turn12search4

我的在线召回参数默认如下：

| 参数 | 默认值 | 我的解释 |
|---|---:|---|
| `dense_top_k` | 20 | 先保留足够多的语义候选 |
| `bm25_top_k` | 20 | 补足品牌名、地名、维度词的精确匹配 |
| `fusion_top_k` | 20 | RRF 之后控制候选数量 |
| `rerank_top_k` | 8 | 精排后留下少量高质量片段 |
| `final_top_k` | 5 | 最终只给回答模型 5 条证据 |

这个配置来自工程折中，而不是论文强制值。我使用 BM25 是因为它对关键词和短字段极其稳定；我使用 RRF 是因为它在无监督融合多个排序结果时常常优于单一路径，并且经典论文直接给出了 `k=60` 的简洁融合式；我把 rerank 候选控制在 8，是因为百炼排序 API 虽然支持更高文档上限，但官方也明确指出超长输入会被截断，排序结果基于截断内容计算，因此我应该尽量把候选数量和单条文本长度都控制在安全区间内。官方当前推荐使用 `qwen3-rerank` 做文本语义检索与 RAG，支持 `top_n` 和 `instruct`，并说明默认排序任务是问答检索。citeturn10view0turn14view1turn14view0

我的监控与更新策略如下。内部监控是必须项；供应商监控是补充项。Google 官方允许在 Cloud Platform Console 和 Google Cloud Operations 中监控 Custom Search JSON API；SerpApi 允许通过 Search Archive API 取回最近 31 天搜索结果。我会同时保留“供应商归档引用”和“内部审计日志”，绝不只依赖供应商侧留档。citeturn8view0turn13view0

| 主题 | 我的默认策略 |
|---|---|
| 软过期 | 按 `collected_at` 判断是否需要重新采集：Search API 30 天；人工核验 60 天；公开攻略 180 天 |
| 硬过期 | 按 `collected_at` 控制在线召回：Search API 90 天；人工核验 180 天；公开攻略 365 天；历史审计记录不物理删除 |
| 增量更新 | 热门城市/酒店每日；普通酒店每周；长尾酒店每月 |
| 审计日志 | 保存 `run_id/provider/query_template/request_hash/search_archive_ref/model/prompt_version/qa_status/operator_id/created_at` |
| 关键指标 | `traceability_coverage`, `parse_success_rate`, `dedupe_drop_rate`, `low_confidence_ratio`, `stale_ratio`, `retrieval_hit_at_5`, `human_override_rate` |
| 风险告警 | `traceability_coverage<100%`、`low_confidence_ratio>30%`、`stale_ratio>20%`、`manual_override_rate` 突增 |

## 工作流里程碑与执行清单

我把整条链路拆成“离线证据构建”和“在线检索回答”两段。前者决定我是否拥有值得召回的数据，后者决定我是否把这些数据用得高效、克制、可解释。

```mermaid
flowchart TD
    A[确定城市与商圈] --> B[生成酒店候选清单]
    B --> B1[生成搜索查询模板]
    B1 --> B2{加载 checkpoint}
    B2 -->|有断点| B3[跳过已完成酒店]
    B2 -->|无断点| C
    B3 --> C[逐家酒店循环处理]
    C --> C1[Search API 批量查询]
    C1 --> D[收集公开摘要与来源链接]
    D --> E[合并公开攻略与用户上传]
    E --> F[人工核验少量关键酒店]
    F --> G[LLM 提炼为评价证据卡]
    G --> H[人工抽查与风控标注]
    H --> I[清洗 去重 同义合并 分层采样]
    I --> I1[事件时间解析 + 置信度打分 + 风险标签检测]
    I1 --> J[即时写入 Chroma 与审计日志]
    J --> J1[保存 checkpoint]
    J1 -->|下一家酒店| C
    J1 -->|全部完成| K[在线检索 Dense + BM25]
    K --> L[RRF 融合]
    L --> M[Rerank 精排]
    M --> N[向 LLM 提供 final_top_k 证据]
    N --> O[生成 review_summary 与 review_confidence]
```

上面的流程图并不是把搜索结果“直接喂给大模型”。它强制要求我先做来源追溯、清洗、结构化、抽查，再进库，最后再在在线阶段做小规模召回。这也是我避免“原始评论过多导致速度失控”和“评论过少导致结论虚高”的核心办法。BM25、RRF、rerank 都是为了把“已入库的候选证据”压缩成最终少量高价值片段。citeturn10view1turn10view0turn14view1

**关键设计改进 — 逐酒店即时入库 + 断点续传**：

原始设计中，所有酒店的采集→提炼→清洗→入库是"先全部采集完，最后统一入库"的批处理模式。这导致中途中断（API 限流、网络异常、手动终止）时，已采集的数据全部丢失，必须从头重跑。优化后的设计改为：

- **逐酒店处理**：每家酒店独立完成完整流水线（采集→提炼→清洗→去重→采样→打分→风险→过期→入库），处理完立即写入 ChromaDB
- **断点续传**：每家酒店入库后保存 `checkpoint.json`（已完成酒店 UID 集合）到 `data/evidence/audit_logs/` 目录，重新运行时自动跳过已完成酒店
- **失败容错**：单酒店处理失败时记录错误并跳过，不中断整体管道，最终报告中列出失败酒店清单
- **全量重跑**：命令行支持 `--no-resume` 参数强制忽略断点，从头执行

我建议的示例时间线如下：

```mermaid
gantt
    title 酒店评价证据管道交付时间线
    dateFormat  YYYY-MM-DD
    axisFormat  %m-%d

    section 规范与样板
    完成字段与来源规则           :a1, 2026-05-20, 5d
    搭建城市商圈样板集           :a2, after a1, 7d

    section 采集与清洗
    Search API 查询模板上线      :b1, after a2, 5d
    清洗与去重规则落地           :b2, after b1, 7d
    LLM 提炼与人工抽查           :b3, after b2, 7d

    section 入库与检索
    Chroma 入库与元数据过滤      :c1, after b3, 5d
    Dense BM25 RRF Rerank 链路   :c2, after c1, 7d
    在线回答联调                 :c3, after c2, 5d

    section 运营与监控
    审计日志与过期更新           :d1, after c3, 5d
    小流量试运行                 :d2, after d1, 7d
```

我将把优先级与里程碑定义为如下表：

| 阶段 | 目标 | 交付物 | 验收标准 |
|---|---|---|---|
| Phase A | 完成来源、字段、合规边界定义 | 本 DEV_SPEC、字段字典、来源声明模板 | 文档冻结，字段审阅通过 |
| Phase B | 建立南昌样板证据集 | 南昌 3–5 个商圈、60–100 家酒店、1000–3000 条证据卡 | `traceability_coverage=100%` |
| Phase C | 打通清洗与 LLM 提炼 | 清洗规则、时间/情绪/严重度结构化、Prompt、JSON 校验器、人工抽查 SOP | `parse_success_rate>=95%`，未知时间不被伪装成近期 |
| Phase D | 打通离线入库与在线召回 | Chroma 集合、Dense/BM25/RRF/Rerank 管道 | `retrieval_hit_at_5` 达到目标基线 |
| Phase E | 建立更新与审计体系 | 过期策略、增量更新任务、审计日志 | 所有生产样本可回溯到 `source_url` |
| Phase F | 小流量上线 | 小规模城市试运行与回归报告 | `low_confidence_ratio`、`stale_ratio` 在阈值内 |

我给出三条可直接用于测试的 JSONL 样本。它们都遵守“保留来源、保留声明、短摘要优先”的原则。

```json
{"evidence_id":"evd_001","hotel_uid":"hotel_hz_xh_a1","hotel_name":"杭州西湖某酒店","hotel_address":"杭州市上城区......","city":"杭州","district":"西湖商圈","source_tier":"search_api","source_platform":"serpapi_google_search","source_url":"https://example.com/search-result-1","source_decl":"由 Search API 公开摘要提炼，非 OTA 原始评论全文","collected_at":"2026-05-20T10:30:00+08:00","review_time_hint":"近一年","event_time":"2025-11-20T12:00:00+08:00","event_time_precision":"range","time_confidence":0.55,"evidence_text":"多处公开信息提到该酒店步行到西湖较方便，但节假日周边打车较慢。","dimension":["location","traffic"],"sentiment":"mixed","sentiment_score":0.10,"severity":0.40,"identity_confidence":0.95,"anti_spam_score":0.88,"confidence":0.76,"risk_flags":[],"is_summary":true,"language":"zh-CN","canonical_hash":"sha256:111"}
{"evidence_id":"evd_002","hotel_uid":"hotel_hz_xh_a1","hotel_name":"杭州西湖某酒店","hotel_address":"杭州市上城区......","city":"杭州","district":"西湖商圈","source_tier":"public_guide","source_platform":"public_travel_guide","source_url":"https://example.com/guide-9","source_decl":"由公开攻略页面总结提炼，保留原链接用于追溯","collected_at":"2026-05-20T10:35:00+08:00","review_time_hint":"未知","event_time":null,"event_time_precision":"unknown","time_confidence":0.20,"evidence_text":"攻略经验普遍认为这家酒店适合景点步行为主的短住，但对睡眠敏感用户需要留意临街房型噪音。","dimension":["location","noise"],"sentiment":"mixed","sentiment_score":-0.15,"severity":0.45,"identity_confidence":0.90,"anti_spam_score":0.82,"confidence":0.68,"risk_flags":["source_single_platform"],"is_summary":true,"language":"zh-CN","canonical_hash":"sha256:222"}
{"evidence_id":"evd_003","hotel_uid":"hotel_hz_xh_a1","hotel_name":"杭州西湖某酒店","hotel_address":"杭州市上城区......","city":"杭州","district":"西湖商圈","source_tier":"manual_verification","source_platform":"manual_review","source_url":"https://example.com/hotel-page","source_decl":"由人工核验公开页面后总结，非原文转载","collected_at":"2026-05-20T10:42:00+08:00","review_time_hint":"近90天","event_time":"2026-04-05T12:00:00+08:00","event_time_precision":"range","time_confidence":0.70,"evidence_text":"人工核验时看到近期公开反馈中对前台响应速度评价较好，但早餐品类被多次提到偏少。","dimension":["service","breakfast"],"sentiment":"mixed","sentiment_score":0.05,"severity":0.50,"identity_confidence":0.98,"anti_spam_score":0.92,"confidence":0.81,"risk_flags":[],"is_summary":true,"language":"zh-CN","canonical_hash":"sha256:333"}
```

我最后给出一份可执行 checklist。它不是“以后再说”的愿望清单，而是我希望工程与产品团队逐项勾选的落地清单。

- [ ] 我已经确定首个样板城市、商圈和酒店覆盖范围  
- [ ] 我已经实现 provider adapter，而不是把系统绑死在单一 Search API 上  
- [ ] 我已经为每条证据定义并强制保存 `source_url`、`source_platform`、`source_decl`  
- [ ] 我已经把“禁止批量爬取 OTA 原始评论全文”写成硬规则  
- [ ] 我已经为用户上传设计来源声明与使用声明  
- [ ] 我已经实现候选片段清洗、广告过滤、短评过滤、去重与同义合并  
- [ ] 我已经为每家酒店定义查看量、入库量和分层采样配额  
- [ ] 我已经实现 LLM 提炼 Prompt、JSON 校验、失败重试和人工抽查 SOP  
- [ ] 我已经实现 `confidence`、`review_confidence` 和 `risk_flags`  
- [ ] 我已经区分 `event_time` 与 `collected_at`，并实现 `event_time_precision`、`time_confidence` 的解析与校验  
- [ ] 我已经实现 `sentiment_score`、`severity`、`identity_confidence`、`anti_spam_score`，为动态信誉提供稳定数据契约  
- [ ] 我已经验证未知时间证据不会单独触发“近期恶化”或“已改善”  
- [ ] 我已经实现逐酒店即时入库，每家酒店处理完毕后立即写入 ChromaDB，而非等全部采集完再统一入库  
- [ ] 我已经实现断点续传（checkpoint.json），中断后重新运行可跳过已完成酒店继续执行  
- [ ] 我已经实现单酒店失败容错，单家酒店处理异常不中断整体管道  
- [ ] 我已经在 Chroma 中建立 `hotel_review_evidence` 与 `travel_guide_evidence` 集合  
- [ ] 我已经为在线检索实现 `dense_top_k`、`bm25_top_k`、`fusion_top_k`、`rerank_top_k`、`final_top_k` 参数化  
- [ ] 我已经为热门酒店、普通酒店和长尾酒店分别配置更新周期  
- [ ] 我已经记录审计日志，并能从任一回答回溯到原始 `source_url` 或归档引用  
- [ ] 我已经建立样板集回归测试，能够比较不同 Prompt、不同采样策略和不同召回参数的效果  
- [ ] 我已经准备好在需要时从 `text-embedding-v3` 平滑迁移到 `text-embedding-v4 + Batch`，或替换 rerank 模型而不影响上层接口设计。阿里云当前官方对大规模非实时处理更推荐 `text-embedding-v4 + Batch`，并已提示 `gte-rerank` 将下线、推荐转向 `qwen3-rerank`。citeturn15view3turn14view1
