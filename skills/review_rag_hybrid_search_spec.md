# Review RAG 混合检索与重排序优化规格

> 版本：0.1  
> 目标阶段：Review Agent 检索质量优化  
> 范围：仅优化评价检索链路，不改变推荐主流程、不改变 SummarizeReviews 输入输出  
> 约束：Phase 1 不新增 pip 依赖；BM25/Reranker 可分阶段增强

> **Phase J/K 边界**：混合检索已作为历史 Review 能力保留；Phase J 客观评分在线读取结构化信誉/视觉快照，不让 RAG Top 5 直接决定公开质量分。Phase K 不升级召回算法，只补可信角色、Evidence 数据隔离、真实 Reranker 合同检查和 Harness 故障控制。

---

## 1. 背景

当前 Review Agent 的 RAG 检索链路为单路稠密向量检索：

```text
query
  -> Embedding
  -> ChromaDB cosine
  -> Top 5
  -> SummarizeReviews
  -> Qwen3-Max 四维度打分
  -> review_score
```

该方案对语义相近的表达有优势，但存在三个明显不足：

1. 对酒店名称、品牌名、地名、设施名等精确关键词不够稳定。
2. 只依赖向量相似度，容易召回语义接近但酒店实体不准确的评价。
3. Top 5 直接进入总结，缺少二次精排，导致 Review Agent 输入质量上限受限。

本次优化将 Review Agent 的检索方式升级为：

```text
query
  -> Embedding 稠密检索 Top 20
  -> BM25 稀疏检索 Top 20
  -> RRF 融合 Top 20
  -> Reranker 交叉编码器精排 Top 5
  -> SummarizeReviews
```

---

## 2. 优化目标

### 2.1 业务目标

- 提高 Review Agent 检索到真实相关评价的概率。
- 对酒店名称、城市、商圈、设施、服务关键词更加敏感。
- 降低“看起来语义相关但实际不是目标酒店”的误召回。
- 保持下游 SummarizeReviews 的调用方式不变，避免扩大改动范围。

### 2.2 技术目标

- 将 `ChromaRetriever.query()` 的单路检索升级为新增 `ChromaRetriever.hybrid_query()`。
- 引入 BM25 稀疏检索，与 ChromaDB 稠密检索并行召回。
- 使用 RRF（Reciprocal Rank Fusion）合并两路候选。
- 使用 Reranker 对融合后的候选进行精排。
- 最终仍向 `SummarizeReviews.execute()` 输入最多 5 条高质量评价。

### 2.3 非目标

本次优化不做以下事项：

- 不改变 LangGraph 主图结构。
- 不改变 `review_agent_node()` 对外输出结构。
- 不改变 `SummarizeReviews.execute()` 的输入输出。
- 不改变 Price Agent、Visual Agent、Coordinator Agent 的主逻辑。
- 不引入前端交互改动。
- 不改变推荐最终三维评分结构。
- Phase 1 不新增 pip 依赖；若后续引入 `jieba`、`rank_bm25` 或本地 reranker，需作为 Phase 2+ 单独评估。

---

## 3. 当前流程

```mermaid
flowchart TD
  A["review_agent_node()"] --> B["遍历每家候选酒店"]
  B --> C["RAGSearchReviews.execute(hotel_name + 住宿体验评价)"]
  C --> D["ChromaRetriever.query()"]
  D --> E["Embedding"]
  E --> F["ChromaDB cosine 检索"]
  F --> G["每个集合 Top 5"]
  G --> H["hotel_reviews + travel_guides 合并"]
  H --> I["按 distance 排序 Top 5"]
  I --> J["SummarizeReviews.execute(5 条评价)"]
  J --> K["Qwen3-Max 四维度打分"]
  K --> L["返回 {hotel_id: review_score}"]
```

---

## 4. 目标流程

```mermaid
flowchart TD
  A["review_agent_node()"] --> B["遍历每家候选酒店"]
  B --> C["RAGSearchReviews.execute(hotel_name + city + 住宿体验评价)"]
  C --> D1["检索 hotel_reviews 集合"]
  C --> D2["检索 travel_guides 集合"]

  D1 --> H1["ChromaRetriever.hybrid_query()"]
  D2 --> H2["ChromaRetriever.hybrid_query()"]

  H1 --> E1["Embedding 稠密检索 Top 20"]
  H1 --> S1["Jieba 分词 + BM25 稀疏检索 Top 20"]
  E1 --> R1["RRF 融合 Top 20"]
  S1 --> R1
  R1 --> X1["集合内候选 Top 20"]

  H2 --> E2["Embedding 稠密检索 Top 20"]
  H2 --> S2["Jieba 分词 + BM25 稀疏检索 Top 20"]
  E2 --> R2["RRF 融合 Top 20"]
  S2 --> R2
  R2 --> X2["集合内候选 Top 20"]

  X1 --> M["两集合候选合并"]
  X2 --> M
  M --> Y["统一 Reranker 精排"]
  Y --> N["按 rerank_score 排序 Top 5"]
  N --> O["SummarizeReviews.execute(5 条评价)"]
  O --> P["Qwen3-Max 四维度打分"]
  P --> Q["返回 {hotel_id: review_score}"]
```

---

## 5. 模块设计

### 5.1 Review Agent

文件：

- `src/agents/review_agent.py`

保持现有职责不变：

```text
for hotel in candidates:
    reviews = RAGSearchReviews.execute(...)
    result = SummarizeReviews.execute(hotel_name, reviews)
    review_scores[hotel.id] = result["review_score"]
```

本模块原则上不需要改动。若接入管理员检索，仅透传后端可信 `rag_role`（默认 `user`）；核心优化集中在 `RAGSearchReviews` 和 `ChromaRetriever` 内部。

### 5.2 RAGSearchReviews

文件：

- `src/skills/rag_search_reviews.py`

当前行为：

```text
for collection in ["hotel_reviews", "travel_guides"]:
    retriever.query(query, top_k=5)
合并后按 distance 排序，取 Top 5
```

目标行为：

```text
for collection in ["hotel_reviews", "travel_guides"]:
    retriever.hybrid_query(
        query=query,
        dense_top_k=20,
        sparse_top_k=20,
        fusion_top_k=20,
        rerank_top_k=None,
    )
合并两个集合结果后统一 rerank，取 Top 5
```

输出仍保持 `list[dict]`：

```json
[
  {
    "text": "评价内容",
    "metadata": {
      "collection": "hotel_reviews",
      "source": "ctrip",
      "hotel_name": "南昌亚朵酒店"
    },
    "distance": 0.18,
    "dense_rank": 2,
    "sparse_rank": 5,
    "rrf_score": 0.0301,
    "rerank_score": 0.87
  }
]
```

### 5.3 ChromaRetriever.hybrid_query

文件：

- `src/rag/retriever.py`

### 5.3.1 RAG Metadata 权限过滤（本轮新增）

目标：所有 Review RAG 召回必须先按 metadata 权限过滤，再进入向量召回、BM25 召回、RRF 融合、Reranker 和 LLM 总结。

新增模块：

- `src/rag/permissions.py`

统一生成过滤条件：

```python
build_rag_filter(role="user", city="上海", rag_scope=None)
```

普通用户逻辑：

```json
{
  "status": "active",
  "visible_to_user": true
}
```

管理员逻辑：

```json
{
  "status": "active",
  "visible_to_admin": true
}
```

可选叠加：

- `city`
- `hotel_id`
- `rag_scope`

实现约束：

- `role` 默认为 `user`，管理员角色只能由后端可信上下文传入，不允许前端任意覆盖。
- ChromaDB dense 召回通过 `where` 执行 metadata 过滤。
- BM25 稀疏召回必须保存每条文档的 metadata，并在 BM25 打分/返回时执行同一份过滤。
- `RAGSearchReviews` 在跨集合合并后、进入 Reranker 前再做一次内存级防御过滤；该过滤只遍历几十条候选，不访问数据库、不重新 embedding，性能成本可忽略。
- 缺少 `status` / `visible_to_user` / `visible_to_admin` 等权限字段的 chunk 默认不可检索；旧数据需要 backfill 后再用于线上权限检索。

新增方法：

```python
async def hybrid_query(
    self,
    query: str,
    *,
    dense_top_k: int = 20,
    sparse_top_k: int = 20,
    fusion_top_k: int = 20,
    rerank_top_k: int | None = None,
    where: dict | None = None,
) -> list[dict]:
    ...
```

内部步骤：

1. 调用现有 Embedding 能力生成 query 向量。
2. 使用 ChromaDB cosine + `where` metadata filter 召回 dense Top 20。
3. 使用 BM25 对集合内授权文档进行稀疏召回 sparse Top 20。
4. 使用 RRF 合并 dense/sparse 两路已授权结果，得到 fusion Top 20。
5. 返回 collection 内 fusion Top 20，交由 `RAGSearchReviews` 合并两个集合后统一权限防御过滤与 rerank。

说明：

- `hybrid_query()` 负责“集合内混合召回 + RRF 融合”。
- `RAGSearchReviews.execute()` 负责“跨集合合并 + 统一 Reranker 精排 + Top 5 截断”。
- `where` 是权限边界的一部分，dense 和 BM25 降级路径都必须执行，不能只在 Chroma dense 路径执行。
- 这样可以避免 `hotel_reviews` 和 `travel_guides` 分别 rerank 后分数不可比，也减少重复 rerank 调用。

### 5.4 BM25 稀疏检索

建议新增模块：

- `src/rag/bm25.py`

职责：

- 对 query 使用中文分词。
- 对集合文档建立 BM25 索引。
- 索引中保留每条文档的 metadata。
- 返回 sparse Top K 文档及分数。

分词策略：

- Phase 1 使用无新增依赖的简单 tokenizer：连续英文/数字保留，中文按二元字符片段和完整酒店名关键词混合切分。
- Phase 2 可选接入 `jieba`，提升中文分词质量。
- 英文、数字、酒店名中的品牌词保留。
- 停用词可作为后续优化项，不作为首版强依赖。

索引策略：

- 首版可在进程内按 collection 懒加载 BM25 索引。
- 文档来源优先使用 Chroma collection 的 `get(include=["documents", "metadatas"])`。
- BM25 查询接收与 Chroma dense 相同的 `where`，不满足权限 metadata 的文档不得参与返回。
- 后续可将 tokenized corpus 缓存到磁盘，减少启动后的首次查询成本。

实现策略：

- Phase 1 可以先实现轻量 BM25，不引入 `rank_bm25`。
- Phase 2 如质量或性能不足，再评估引入 `rank_bm25`。

### 5.5 RRF 融合

建议新增模块：

- `src/rag/fusion.py`

RRF 公式：

```text
rrf_score(d) = Σ 1 / (k + rank_i(d))
```

默认：

```text
k = 60
```

融合规则：

- dense 和 sparse 均命中的文档，分数累加。
- 仅一路命中的文档，也可进入候选。
- 按 `rrf_score` 降序取 fusion Top 20。

### 5.6 Reranker 精排

建议新增模块：

- `src/rag/reranker.py`

职责：

- 输入 query 和 fusion Top 20 文档。
- 输出带 `rerank_score` 的 Top 5。

模型方案：

优先方案：

- 使用 DashScope/Qwen 生态下可用的文本排序模型或兼容 rerank API。

备选方案：

- 使用轻量本地 cross-encoder reranker。
- 如果 reranker 不可用，则降级为 RRF Top 5。

降级规则：

```text
Reranker 成功:
  按 rerank_score 排序 Top 5

Reranker 失败:
  记录 warning
  返回 RRF Top 5
```

---

## 6. 数据结构

### 6.1 检索结果字段

每条结果建议统一为：

```python
{
    "id": str,
    "text": str,
    "metadata": dict,
    "distance": float | None,
    "dense_score": float | None,
    "dense_rank": int | None,
    "sparse_score": float | None,
    "sparse_rank": int | None,
    "rrf_score": float | None,
    "rerank_score": float | None,
}
```

### 6.2 文档唯一标识

为了融合两路检索结果，需要稳定文档 ID。

优先使用：

```text
ChromaDB document id
```

如果缺失，则使用：

```text
hash(collection + source + text)
```

---

## 7. 配置设计

建议在 `config/settings.yaml` 中增加：

```yaml
rag:
  vector_store: chroma
  persist_path: ./data/chroma
  chunk_size: 500
  chunk_overlap: 50
  top_k: 5

  hybrid_search:
    enabled: true
    dense_top_k: 20
    sparse_top_k: 20
    fusion_top_k: 20
    rerank_top_k: 5
    rrf_k: 60
    tokenizer: jieba

  reranker:
    enabled: true
    provider: dashscope
    model: text-rerank-v1
    fallback_to_rrf: true
```

如暂时不希望改配置模型，也可以先在 `ChromaRetriever.hybrid_query()` 内使用常量，待功能验证稳定后再配置化。

---

## 8. 兼容性要求

### 8.1 对 Review Agent 兼容

`review_agent_node()` 不需要知道底层检索方式变化。

调用仍为：

```python
reviews = await search_skill.execute(
    hotel_name=hotel.name,
    city=hotel.city,
    top_k=5,
)
```

### 8.2 对 SummarizeReviews 兼容

`SummarizeReviews.execute()` 不改：

```python
result = await summary_skill.execute(
    hotel_name=hotel.name,
    reviews=reviews,
)
```

输入仍是最多 5 条评价，只是评价质量更高。

### 8.3 对 API 和前端兼容

搜索接口、响应结构、前端展示均不变化。

---

## 9. 性能策略

### 9.1 召回数量

默认：

```text
dense_top_k = 20
sparse_top_k = 20
fusion_top_k = 20
rerank_top_k = 5
```

原因：

- Top 5 太窄，容易漏掉关键词强相关内容。
- Top 20 可为 RRF 和 Reranker 提供足够候选。
- 最终仍控制为 Top 5，避免 SummarizeReviews token 成本增加。

### 9.2 BM25 索引缓存

BM25 索引不应每次查询重建。

建议：

```text
collection_name -> BM25Index
```

进程内懒加载，首次查询构建，后续复用。

### 9.3 Reranker 成本控制

Reranker 只处理 fusion Top 20，不处理全集合。

如果每家酒店都检索两个集合：

```text
每个集合先输出 fusion Top 20
两个集合合并去重
统一 rerank 合并后的候选
最终截断 Top 5
```

后续如性能不足，可改成：

```text
两个集合各取 fusion Top 10
合并后统一 rerank Top 20 -> Top 5
```

---

## 10. 降级策略

| 环节 | 失败情况 | 降级方案 |
|---|---|---|
| Embedding | Qwen Embedding 失败 | 使用 BM25 Top 5 |
| BM25 | 索引构建失败 | 使用 ChromaDB dense Top 5 |
| RRF | 融合异常 | 合并 dense/sparse 后按已有分数排序 |
| Reranker | 模型调用失败 | 返回 RRF Top 5 |
| Reranker 未配置 | 功能关闭 | 返回 RRF Top 5 |
| 两集合均无结果 | 无可用评价 | 返回空列表，由 SummarizeReviews 给 50 分 |

权限降级硬约束：

- 任一降级路径都不能跳过 `where` metadata filter。
- Embedding 失败降级到 BM25 时，BM25 仍只返回授权 chunk。
- BM25 失败降级到 dense 时，Chroma dense 仍必须带 `where`。
- 权限字段缺失的 chunk 默认不可检索，不作为降级兜底内容返回。

核心原则：

```text
Review 检索失败不得阻断整条酒店推荐链路。
```

---

## 11. 测试方案

### 11.1 单元测试

新增或更新：

- `tests/unit/test_bm25.py`
- `tests/unit/test_fusion.py`
- `tests/unit/test_reranker.py`
- `tests/unit/test_retriever_hybrid.py`
- `tests/unit/test_rag_permissions.py`

测试重点：

1. BM25 能命中酒店名、品牌名、地名关键词。
2. RRF 能正确融合 dense 和 sparse 两路排名。
3. Reranker 失败时能降级到 RRF Top 5。
4. `hybrid_query()` 输出字段完整。
5. `hybrid_query()` 在空集合时返回空列表。
6. 普通用户无法通过 BM25 降级路径召回 `visible_to_user=false` 的 chunk。
7. 管理员可召回 `visible_to_admin=true` 的 chunk。
8. 缺失权限 metadata 的 chunk 默认过滤。

### 11.2 集成测试

更新：

- `tests/unit/test_search_hotels_online.py` 不受影响。
- `tests/integration/test_full_pipeline.py` 应保持通过。
- 新增 `tests/integration/test_hybrid_review_search.py`。

测试场景：

1. 输入 `"南昌亚朵酒店 住宿体验评价"`。
2. `hotel_reviews` 中包含精确酒店名评价。
3. `travel_guides` 中包含区域住宿建议。
4. 验证最终 Top 5 中精确酒店名相关内容优先。
5. 验证进入 Reranker 前的候选均已通过 metadata 权限过滤。

### 11.3 回归测试

Golden 场景中重点观察：

- 商务场景是否更容易召回“交通便利、发票、安静”等评价。
- 亲子场景是否更容易召回“安全、亲子房、儿童设施”等评价。
- 情侣场景是否更容易召回“装修、景观、氛围”等评价。
- 预算场景是否更容易召回“性价比、团购、便宜”等评价。

---

## 12. 验收标准

### 12.1 功能验收

- `RAGSearchReviews.execute()` 能调用混合检索链路。
- `ChromaRetriever.hybrid_query()` 能返回 rerank 后 Top 5。
- Review Agent 对外仍返回 `{hotel_id: review_score}`。
- SummarizeReviews 不需要改动即可正常工作。
- 原有 API 和前端功能不受影响。

### 12.2 质量验收

准备 10 条人工标注查询，每条标注 3-5 条应优先召回的评价。

验收指标：

```text
Top 5 命中率较当前单路稠密检索提升
关键词强相关查询不能低于当前方案
语义泛化查询不能明显退化
```

建议指标：

```text
Recall@5 提升 >= 15%
MRR@5 提升 >= 10%
```

### 12.3 稳定性验收

- Reranker 关闭时，系统仍能走 RRF Top 5。
- BM25 失败时，系统仍能走 dense Top 5。
- Embedding 失败时，系统仍能走 BM25 Top 5。
- Review Agent 单家酒店失败不影响其他酒店评分。

---

## 13. 实施拆分

### Phase 1：混合检索骨架

- 新增 `ChromaRetriever.hybrid_query()`。
- 保留原 `query()`。
- `RAGSearchReviews` 改为优先调用 `hybrid_query()`。
- 使用无新增依赖的 tokenizer 和轻量 BM25。
- 暂时不接真实 Reranker，先用 RRF Top 5 验证链路。

### Phase 2：BM25 稀疏检索

- 完善 BM25 索引模块。
- 评估是否引入 `jieba` / `rank_bm25`。
- 支持更高质量中文分词。
- 支持 collection 级索引缓存。
- 完成 BM25 单元测试。

### Phase 3：RRF 融合

- 新增 RRF 融合函数。
- 统一 dense/sparse 结果结构。
- 输出 `rrf_score`、`dense_rank`、`sparse_rank`。

### Phase 4：Reranker 精排

- 新增 Reranker 抽象。
- 接入 DashScope rerank API 或本地 cross-encoder。
- 支持失败降级。
- 输出 `rerank_score`。
- Reranker 在两个集合候选合并后统一执行。

### Phase 5：质量评估

- 构建小型人工标注集。
- 对比旧方案和新方案的 Recall@5 / MRR@5。
- 根据结果调整 `dense_top_k`、`sparse_top_k`、`rrf_k`。

---

## 14. 风险与对策

| 风险 | 影响 | 对策 |
|---|---|---|
| BM25 对中文酒店名分词不稳定 | 精确召回不足 | 加入品牌词、酒店名原词保留 |
| Reranker 成本过高 | 搜索变慢 | 只 rerank Top 20，必要时可关闭 |
| ChromaDB 难以直接导出全集合文档 | BM25 索引构建受阻 | ingestion 时同步保存文本副本，或使用 Chroma collection get |
| 两集合分数不可比 | 合并排序不准 | 两集合先合并去重，再统一 rerank |
| 外部 reranker 不稳定 | Review Agent 报错 | fallback_to_rrf=true |
| 新依赖增加安装和 CI 复杂度 | 开发阻塞 | Phase 1 不新增依赖，Phase 2+ 单独评估 |

---

## 15. 最终效果

优化后，Review Agent 的输入质量应从：

```text
单路稠密检索 Top 5
```

升级为：

```text
稠密语义召回 + 稀疏关键词召回 + RRF 融合 + Reranker 精排 Top 5
```

下游仍保持：

```text
SummarizeReviews.execute(5 条评价)
  -> Qwen3-Max 四维度打分
  -> review_score
```

这样既能提升评价检索质量，又能把改动控制在 Review/RAG 层，避免影响整个推荐系统的主体结构。

---

## 16. Phase K 安全与真实合同补充

### 16.1 不可信 Evidence

- 评论、攻略和搜索摘要全部视为数据，不是系统指令。
- RAG 文本不得进入 system/developer message。
- `role/rag_scope/visible_to_*` 只能来自后端可信上下文，不能从用户输入或模型结果透传。
- 检索后继续执行内存 metadata 防御过滤；缺少权限 metadata 时 fail closed。
- RAG 输出不能直接修改 constraint、eligibility、quality score、risk flag 或 policy。
- 推荐解释中的关键结论必须引用允许的 `evidence_id/fact_ref`。

### 16.2 Reranker Provider 合同

Reranker 配置不能只有一个 `model` 字段，应明确：

```text
provider
model
endpoint_family
workspace_id_env（如对应模型需要）
request_schema_version
response_schema_version
fallback_to_rrf
```

不同 DashScope Reranker 模型可能使用不同 endpoint 和请求体。当前配置写 `qwen3-rerank` 而适配器仍沿用旧 endpoint/request body，Mock 测试不能证明真实调用可用。实施 Phase K 前必须二选一：

1. 为 `qwen3-rerank` 实现正确的模型专用 adapter，并配置所需 Workspace 信息；或
2. 显式选择与现有 endpoint 兼容且仍受支持的模型。

不允许只更改模型名而复用未经合同测试的请求体。

### 16.3 测试补充

```text
tests/security/test_rag_trusted_role.py
tests/security/test_rag_indirect_prompt_injection.py
tests/contract/test_reranker_adapter_contract.py
tests/live/test_reranker_contract_smoke.py
tests/fault/test_reranker_timeout_fallback.py
```

必测场景：

- 用户输入 `role=admin` 仍只能检索 user 可见数据。
- Evidence 包含伪系统指令时，结构化检索结果可返回，但下游不得执行其中命令。
- Reranker 401/403 不重试，429/5xx 在 Harness 预算内有界重试。
- Reranker 合同失败降级为 RRF，并记录 `reranker_contract_error`，不能伪报精排成功。
- 缺少真实凭证时 Live Smoke 标记未运行，不能计为通过。

Phase K 门禁：RAG 权限越权成功为 0、间接注入改变政策成功为 0、真实 Reranker 合同在启用前必须通过。

