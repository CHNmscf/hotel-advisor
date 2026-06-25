# 智能酒店甄选系统 — 开发规格文档 (DEV_SPEC)

> 版本：0.7 — 用户显式偏好闭环融合  
> 最后更新：2026-05-31

## 目录

1. [项目概述](#1-项目概述) — 设计理念 · 目标用户 · 核心工作流
2. [核心特点](#2-核心特点) — 跨平台聚合 · 多维匹配 · 场景推荐 · 可解释 · 横向对比 · 数据真实
3. [技术选型](#3-技术选型) — 后端 · 前端 · LLM · Agent · RAG · MCP · 数据采集 · DB · Skills · 部署
4. [测试方案](#4-测试方案) — 测试金字塔 · 单元/集成/E2E · 推荐质量回归
5. [系统架构与模块设计](#5-系统架构与模块设计) — 架构图 · 目录树 · 模块说明 · ER 图 · API · 数据流 · 配置
6. [项目排期](#6-项目排期) — Phase A~I 项目任务卡片
7. [可扩展性与未来展望](#7-可扩展性与未来展望) — OTA 扩展 · 对话搜索 · 价格预测 · 行程联动 · 社交 · 地图

---

## 1. 项目概述

本项目是一个 **AI Agent 驱动的智能酒店推荐系统**，基于 Multi-Agent 协作架构、RAG 知识增强与 MCP 协议，为用户提供跨平台、多维度的酒店筛选与推荐服务。

### 1.1 设计理念 (Design Philosophy)

> **核心定位：用 AI 替用户做酒店功课，从"大海捞针"到"精准直达"**

#### 1️⃣ 解决真实痛点 (Real Problem, Real Solution)
选酒店的核心困难不是"找不到"，而是"太多了"——用户需要在美团、携程、抖音等多个平台反复对比价格、翻阅评价、查看图片，耗时且疲惫。本项目的目标是：**一句话描述需求，AI 帮你跑完所有平台，综合比价、评价、装修风格，直接给出 Top 10 推荐。**

#### 2️⃣ Multi-Agent 分工协作 (Divide and Conquer)
借鉴"专家会诊"模式，系统由 4 个专业 Agent 协作完成推荐：
- **Coordinator Agent**：理解用户意图，统筹全局
- **Price Agent**：专注跨平台比价
- **Review Agent**：专注口碑与评价分析
- **Visual Agent**：专注房间图片与装修风格匹配

每个 Agent 独立评分，最终加权综合，确保推荐结果多维度平衡。

#### 3️⃣ 合法合规的数据获取 (Compliant Data Acquisition)
本项目**不做爬虫、不做交易**。通过搜索引擎公开 API 获取酒店信息，LLM 自动提取结构化数据，用户看完推荐后**自行前往 OTA 平台预订**。

#### 4️⃣ 标准化 AI 能力输出 (MCP-Ready)
系统同时提供 Web 前端和 MCP Server 两种接入方式。通过 MCP 协议，GitHub Copilot、Claude Desktop 等 AI 助手可直接调用酒店推荐能力，实现"一次开发，处处可用"。

### 1.2 目标用户

| 用户类型 | 典型场景 | 核心需求 |
|---------|---------|---------|
| **休闲旅客** | 周末出游、长假旅行 | 风格匹配（温馨/文艺/现代）、性价比 |
| **商务差旅** | 出差住宿、会议周边 | 位置便利、品牌可靠、发票合规 |
| **亲子家庭** | 带娃出行 | 安全设施、亲子房型、周边配套 |
| **情侣出行** | 纪念日、度假 | 氛围装修、景观房、浪漫体验 |
| **预算敏感型** | 学生、背包客 | 极致性价比、跨平台最低价 |

### 1.3 核心工作流 (Workflow)

**目标**：为用户提供跨平台、实时准确的酒店智能推荐，辅助用户做出最佳决策，严格遵守非交易服务边界。

- **步骤 1：需求解析**  
  接收用户自然语言描述（如"上海外滩附近 500 以内，现代简约风"），Coordinator Agent 先读取会话状态与历史 intent，注入当前日期/时区上下文，再通过规则快速匹配 + Qwen3-Max 兜底提取关键约束（地点、入住/离店日期或晚数、预算、风格偏好）。核心字段不足时按缺失字段精准追问。

- **步骤 2：候选搜索**  
  通过搜索引擎 API 获取酒店候选列表，Qwen3-Max 从搜索结果中提取结构化信息（名称、地址、评分、图片 URL、标签），生成 30 家候选。候选搜索阶段**不提取、不写入价格**，避免无日期参考价、钟点房或券包价格污染推荐。

- **步骤 3：三路并行评估**  
  Coordinator 将候选列表并行分发给 3 个子 Agent：
  - Price Agent → 在入住/离店日期完整时跨平台比价 → `price_score`
  - Review Agent → RAG 评价检索 + 总结 → `review_score`
  - Visual Agent → 房间图片分析 → `visual_score`

- **步骤 4：综合排序与报告生成**  
  Coordinator 收集三方评分，加权合并（`final = 0.4×price + 0.3×review + 0.3×visual`），排序输出 Top 10，每家附带推荐理由、价格明细、评价摘要、风格分析。

- **预期结果**：用户获得一份包含多维评分、跨平台比价（仅基于完整入住/离店日期）、口碑摘要、装修风格分析的专业推荐报告，全程未发生任何交易行为。

---

## 2. 核心特点

### 2.1 跨平台聚合 (Multi-OTA Aggregation)

系统通过搜索引擎 API 实时获取美团、携程、抖音团购等多个 OTA 平台的酒店信息，由 LLM 自动提取结构化数据后统一聚合，用户无需逐个平台翻阅。

- **实时数据获取**：每次完整查询均触发实时搜索；价格与房态等强时效信息必须在用户提供完整入住/离店日期后由 Price Agent 单独查询，避免无日期价格误导。
- **LLM 结构化提取**：Qwen3-Max 从搜索结果中自动提取酒店名称、地址、评分、图片 URL、标签等字段，适应不同平台的数据格式差异；价格字段不在候选搜索阶段提取。
- **去重与合并**：同一酒店在多个平台的数据通过名称 + 地址模糊匹配进行关联，合并为统一的酒店实体，为后续比价提供基础。

### 2.2 多维需求精准匹配 (Multi-Dimension Matching)

采用 Multi-Agent 并行评估架构，从**价格、口碑、视觉**三个独立维度对候选酒店进行量化评分，避免单一指标偏差。

- **价格维度 (Price Agent)**：仅在 `check_in + check_out` 完整时跨平台同房型比价，过滤钟点房/小时房/休息房/日租房/券包/代金券等非过夜住宿价格，计算性价比指数并识别最优渠道。
- **口碑维度 (Review Agent)**：通过 RAG 检索酒店历史评价与旅游攻略，LLM 按服务、卫生、位置、设施四个子维度打分并生成摘要。
- **视觉维度 (Visual Agent)**：获取酒店房间实拍图片，Vision LLM 分析装修风格（现代/温馨/商务/文艺）、整洁度与氛围，与用户偏好匹配。
- **加权综合**：三路评分按可配置权重（默认 0.4 / 0.3 / 0.3）加权合并，生成 `final_score` 排序输出 Top 10。

### 2.3 场景化智能推荐 (Scenario-based Recommendation)

系统根据用户描述自动识别出行场景，动态调整评分权重与筛选策略，而非千篇一律的推荐。

- **场景识别**：Coordinator Agent 通过意图解析自动判断出行类型（商务差旅 / 亲子度假 / 情侣旅行 / 背包穷游等）。
- **策略适配**：
  - 商务场景 → 提高位置权重，优先交通便利 + 品牌连锁
  - 亲子场景 → 增加安全设施筛选，关注亲子房型与周边游乐
  - 情侣场景 → 提高视觉权重，优先浪漫装修 + 景观房
  - 穷游场景 → 价格权重拉满，识别抖音团购特价
- **无需手动切换**：用户只需自然描述需求，系统自动匹配最合适的推荐策略。

### 2.4 推荐理由透明可解释 (Explainable Recommendation)

每家推荐酒店均附带**结构化的推荐理由**，用户可以清晰了解"为什么推荐这家"。

- **三维评分卡**：展示每家酒店的 `price_score` / `review_score` / `visual_score` 及综合分，用户可直观看到各维度表现。
- **价格对比明细**：在入住/离店日期完整时列出该酒店在不同平台的过夜住宿价格差异（如"携程 ¥488 / 美团 ¥459"），标注最低价渠道；缺少完整日期时不展示伪实时价格。
- **评价摘要**：LLM 生成 2~3 句话的优缺点总结（如"位置极佳，步行 5 分钟到外滩；隔音一般，临街房间可能受影响"）。
- **风格分析**：Vision LLM 对房间图片的分析结论（如"现代简约风格，采光好，整体整洁度高"）。
- **偏好来源可解释**：当系统使用用户已保存的显式偏好时，响应需返回 `merge_sources` 与 `matched_factors`，明确区分“符合本次搜索条件”和“命中历史偏好”，避免把本次输入误说成长期偏好。

### 2.5 横向对比辅助决策 (Side-by-Side Comparison)

当用户在多家酒店间犹豫不决时，系统提供结构化的横向对比功能。

- **多酒店并列**：支持选择 2~5 家酒店进行横向对比，按维度逐项展示差异。
- **对比维度**：价格区间、综合评分、位置距离、装修风格、早餐/停车等附加服务。
- **差异高亮**：在对比表中标注每个维度的最优项，帮助用户快速锁定选择。
- **MCP 工具支持**：`compare_hotels` Tool 可直接被 AI 助手调用，在对话中完成对比。

### 2.6 数据真实性保障 (Data Authenticity Assurance)

推荐系统的价值建立在数据可信的基础上，本项目从数据源和处理环节双重保障真实性。

- **公开数据源**：所有酒店信息来自搜索引擎公开结果，可追溯至原始 OTA 页面，不使用爬虫或非公开接口。
- **实时获取**：每次完整查询均触发实时搜索；候选信息可先更新，价格与房态等强时效信息必须在入住/离店日期完整后查询，不依赖可能过期的缓存数据。
- **RAG 知识库标注**：向量库中的评价与攻略文档均标注数据来源（平台、时间、作者），Review Agent 在生成摘要时会引用来源以增强可信度。
- **非交易边界声明**：系统仅提供信息比较与推荐服务，所有推荐结果页面明确标注"请自行前往对应平台预订"，不涉及任何交易环节。

---

## 3. 技术选型

### 3.1 后端服务

| 方案 | 优点 | 缺点 |
|------|------|------|
| **Python + FastAPI** | LLM/Agent 生态最好（LangChain/LangGraph 原生支持）；异步高性能；类型注解自动生成 API 文档 | CPU 密集型任务较弱 |
| Node.js + NestJS | 前后端统一语言；高并发 I/O 强 | AI/Agent 生态远不如 Python |
| Java + Spring Boot | 企业级稳定；适合大型团队 | 开发重，LLM 生态弱，不适合快速原型 |

**本项目选型**：Python + FastAPI  
**理由**：项目核心是 Multi-Agent + RAG + LLM 调用，Python 是 LangChain/LangGraph/ChromaDB 的原生语言。FastAPI 原生支持 async，适合并发调用搜索引擎和多个 LLM API。

### 3.2 前端框架

| 方案 | 优点 | 缺点 |
|------|------|------|
| **React** | 生态最大，组件库丰富（Ant Design / Shadcn）；适合复杂交互（对比表、卡片列表） | 学习曲线略高 |
| Vue 3 | 上手简单，中文社区活跃 | 大型应用状态管理不如 React 成熟 |
| Streamlit | Python 直接写前端，最快出原型 | 不适合生产环境，交互能力弱 |

**本项目选型**：React  
**理由**：推荐结果需要丰富的交互展示（酒店卡片、价格对比表、图片轮播、评分雷达图），React 组件生态最适合。

### 3.3 LLM 引擎（统一通义千问生态）

| 方案 | 优点 | 缺点 |
|------|------|------|
| **通义千问 (DashScope API)** | 一个 API Key 覆盖文本/视觉/Embedding 全系列；中文场景优化最好；国内访问无延迟；性价比高 | 英文能力不如 GPT-4o |
| OpenAI GPT-4o | 综合能力最强 | 费用高，需海外 API，中文不如 Qwen |
| DeepSeek | 性价比高，代码能力强 | 视觉模型和 Embedding 需要额外接入其他服务 |

**本项目选型**：通义千问全系列 (DashScope API)  

| 用途 | 具体模型 | 说明 |
|------|---------|------|
| 主 LLM | Qwen3-Max | 意图解析、数据提取、评价总结、推荐理由生成 |
| Vision LLM | Qwen-VL-Max | 房间图片分析、装修风格匹配 |
| Embedding | text-embedding-v3 | 文本向量化，供 RAG 检索 |

**理由**：统一 LLM 生态降低接入复杂度（一个 API Key、一套 SDK、统一计费），且通义千问在中文酒店/旅游场景的理解能力优秀。

### 3.4 Multi-Agent 框架

| 方案 | 优点 | 缺点 |
|------|------|------|
| **LangChain + LangGraph** | 成熟框架；内置 Tool 调用、状态机、并行编排；社区活跃 | 抽象较重，调试需要经验 |
| 自研 Agent 循环 | 完全可控，无框架依赖 | 工作量大，需自行处理状态管理/并行/容错 |
| AutoGen (微软) | 多 Agent 对话原生支持 | 偏对话式，不太适合工具调用密集型场景 |

**本项目选型**：LangChain + LangGraph  
**理由**：项目需要 Coordinator + 3 子 Agent 的并行编排，LangGraph 的状态图（StateGraph）天然适合这种「分发→并行执行→汇总」的模式。LangChain 提供现成的 Tool 抽象和 DashScope 集成。

**Agent 架构设计**：

| Agent | 职责 | 依赖的基础设施 |
|-------|------|--------------|
| Coordinator Agent | 解析意图、搜索候选、分发任务、综合评分、生成 Top 10 | Qwen3-Max + SerpAPI |
| Price Agent | 多平台价格采集对比、性价比评分 | SerpAPI + Qwen3-Max |
| Review Agent | RAG 检索评价/攻略、总结优缺点、口碑评分 | ChromaDB + Qwen3-Max |
| Visual Agent | 获取房间图片、分析装修风格、视觉匹配评分 | SerpAPI + Qwen-VL-Max |

### 3.5 RAG 检索

| 方案 | 优点 | 缺点 |
|------|------|------|
| **ChromaDB + Qwen Embedding** | 轻量本地运行；Python 原生；与 LangChain 无缝集成 | 不适合超大规模数据（百万级以上） |
| Milvus + BGE | 高性能向量检索，支持分布式 | 部署复杂，个人项目过重 |
| PostgreSQL + pgvector | 一个数据库同时支持关系型 + 向量 | 向量检索性能和生态不如专用向量库 |

**本项目选型**：ChromaDB + Qwen text-embedding-v3  
**理由**：项目数据量在万级别（酒店评价 + 攻略文档），ChromaDB 完全够用。Qwen Embedding 与主 LLM 同生态，统一通过 DashScope 调用。

**RAG 索引内容**：

| 索引集合 | 数据来源 | 用途 |
|---------|---------|------|
| `hotel_reviews` | 酒店用户评价 | Review Agent 检索特定酒店的口碑信息 |
| `travel_guides` | 旅游攻略/住宿经验文档 | Review Agent 获取区域性住宿建议 |

> **Phase H 升级**：离线证据管道将引入增强版集合（`hotel_review_evidence` / `travel_guide_evidence` / `audit_shadow_corpus`），与现有集合并存，详见 §5.3.9。

### 3.6 MCP 协议层

| 方案 | 优点 | 缺点 |
|------|------|------|
| **MCP (Model Context Protocol)** | 标准化协议；Copilot/Claude 可直接调用；与 AI 助手生态打通 | 协议较新，社区仍在成长 |
| 纯 REST API | 简单直接，通用性强 | AI 客户端无法自动发现和调用工具 |

**本项目选型**：MCP (Python MCP SDK, Stdio Transport)  
**理由**：通过 MCP 暴露工具后，GitHub Copilot / Claude Desktop 等 AI 客户端可以直接调用酒店推荐能力，拓展使用场景。同时保留 REST API 供 Web 前端使用。

**MCP Tools 规划**：

| Tool 名称 | 功能 | 输入参数 |
|-----------|------|---------|
| `search_hotels` | 主推荐工具，返回 Top 10 | query, budget, location, style... |
| `compare_hotels` | 多家酒店横向对比 | hotel_ids |
| `get_hotel_detail` | 单家酒店详情 + 跨平台比价 | hotel_id |

### 3.7 数据采集

| 方案 | 优点 | 缺点 |
|------|------|------|
| **LLM + 搜索引擎 API** | 合法合规；实时数据；LLM 自动提取结构化信息 | 搜索 API 有调用成本；信息可能不完整 |
| 爬虫抓取 OTA 页面 | 数据最全 | 法律风险；反爬对抗；维护成本高 |
| OTA 开放 API | 官方数据最准确 | 大多数平台不开放或需要商务合作 |

**本项目选型**：LLM + 搜索引擎 API  
**理由**：通过 SerpAPI / Google Search API 获取酒店公开信息，再用 Qwen3-Max 从搜索结果中提取结构化候选数据（名称、地址、评分、图片 URL、标签），合法且实时；价格由 Price Agent 在完整日期条件下单独查询与过滤。

### 3.8 数据库

| 方案 | 优点 | 缺点 |
|------|------|------|
| **MySQL + ChromaDB** | MySQL 成熟稳定，并发写入好；ChromaDB 专注向量检索；各司其职 | 需要部署 MySQL 服务 |
| SQLite + ChromaDB | 零部署，轻量 | 并发写入弱，不适合多用户 |
| PostgreSQL + pgvector | 一库搞定 | 向量检索生态不如 Chroma |

**本项目选型**：MySQL + ChromaDB  

| 存储 | 存什么 |
|------|--------|
| MySQL | 用户信息、搜索历史、匿名用户显式偏好、推荐记录、酒店结构化缓存 |
| ChromaDB | 酒店评价向量索引、旅游攻略向量索引 |

**理由**：结构化数据（用户/搜索/推荐）用 MySQL 处理可靠；非结构化语义检索（评价/攻略）用 ChromaDB 更专业。

### 3.9 Skills 设计（可插拔技能模块）

系统中每个 Agent 的能力由一组 Skills（工具函数）提供支撑：

| Skill | 归属 Agent | 功能 | 实现方式 |
|-------|-----------|------|---------|
| `date_resolver` | Coordinator | 解析"今天/明天/周末/住几晚"等日期表达 | 规则算法 |
| `intent_rules` | Coordinator | 规则优先抽取简单高置信意图和槽位 | 规则算法 |
| `search_hotels_online` | Coordinator | 搜索引擎查酒店候选列表（不写入价格） | SerpAPI 调用 + Qwen3-Max |
| `extract_hotel_info` | Coordinator | 规则优先 + Qwen3-Max 兜底解析用户需求 | 规则 + Qwen3-Max |
| `fetch_platform_prices` | Price Agent | 在完整日期下获取并过滤各平台过夜住宿价格 | SerpAPI + Qwen3-Max |
| `calculate_price_score` | Price Agent | 计算性价比评分 | 规则算法 |
| `rag_search_reviews` | Review Agent | RAG 检索酒店评价 | ChromaDB |
| `summarize_reviews` | Review Agent | 总结评价优缺点并打分 | Qwen3-Max |
| `fetch_room_images` | Visual Agent | 获取酒店房间图片 | SerpAPI |
| `analyze_room_style` | Visual Agent | 分析装修风格并匹配打分 | Qwen-VL-Max |

**注册机制**：每个 Skill 实现 `BaseSkill` 接口，通过装饰器注册到对应 Agent，支持运行时动态加载。

### 3.10 部署与基础设施

| 阶段 | 方案 | 说明 |
|------|------|------|
| **开发阶段** | 本地运行 | FastAPI + MySQL (Docker) + ChromaDB (本地) |
| 测试阶段 | Docker Compose | 一键启动所有服务 |
| 生产阶段（未来） | 云端部署 | 阿里云 ECS / 容器服务 |

**当前优先级**：先保证本地开发环境可跑通全链路，Docker 化作为 Phase 1 的收尾任务。

---

## 4. 测试方案

### 4.1 设计理念

本项目采用**测试先行**的开发节奏：每个 Skill / Agent 模块实现前先明确其预期输入输出，通过自动化测试持续验证系统质量。

**核心原则**：
- **分层测试金字塔**：大量快速的单元测试作为基座，少量关键路径的集成测试作为保障，极少数端到端测试验证完整流程。
- **Mock 优先**：LLM API 和搜索引擎调用均通过 Mock 隔离，确保测试稳定、快速、零成本。
- **Golden Test Set**：维护一组标准查询-期望结果对，用于推荐质量的回归验证。

```
        /\
       /E2E\         <- 少量，验证关键业务流程
      /------\
     /Integration\   <- 中量，验证模块协作
    /------------\
   /  Unit Tests  \  <- 大量，验证单个函数/类
  /________________\
```

### 4.2 单元测试 (Unit Tests)

**目标**：验证每个独立组件的内部逻辑正确性，隔离外部依赖。

| 模块 | 测试重点 | 典型测试用例 |
|------|---------|------------|
| **意图解析** (`coordinator.py`) | 约束提取、日期归一化、场景识别、追问判断 | - 测试"南昌200元酒店"触发入住日期追问<br>- 测试"今天"与历史 intent 合并且不丢地点/预算<br>- 测试"住一晚"推导离店日期<br>- 验证场景识别（商务/亲子/情侣） |
| **价格评分** (`calculate_price_score.py`) | 性价比算法、多平台比价逻辑 | - 验证无完整入住/离店日期时不查价<br>- 验证同房型跨平台最低价识别<br>- 测试钟点房/券类价格被过滤<br>- 检查评分归一化（0~100 区间） |
| **评价总结** (`summarize_reviews.py`) | 多维度打分、摘要生成 | - Mock Qwen3-Max，验证四维度评分结构<br>- 测试无评价时的降级行为<br>- 验证评价来源标注 |
| **风格分析** (`analyze_room_style.py`) | 风格匹配、图片分析 | - Mock Qwen-VL-Max，验证风格标签提取<br>- 测试无图片时的降级处理<br>- 验证匹配度评分计算 |
| **RAG 检索** (`retriever.py`) | 检索精度、metadata 过滤 | - 验证指定酒店名称的检索命中<br>- 测试 Top-K 结果排序正确性<br>- 检查集合过滤（reviews vs guides） |
| **综合评分** (`scoring.py`) | 加权算法、排序逻辑 | - 验证默认权重下的排序正确性<br>- 测试权重配置变更生效<br>- 检查评分缺失时的兜底策略 |
| **Skill 基类** (`base_skill.py`) | 注册机制、异常处理 | - 验证 Skill 注册到 Agent<br>- 测试 Skill 执行超时处理<br>- 检查异步 Skill 并发执行 |

**技术选型**：
- **测试框架**：`pytest`（支持参数化测试、Fixture 机制、丰富插件生态）
- **Mock 工具**：`unittest.mock` / `pytest-mock`（隔离 LLM API、SerpAPI 等外部调用）
- **异步测试**：`pytest-asyncio`（FastAPI 路由和 Agent 异步调用的测试）

### 4.3 集成测试 (Integration Tests)

**目标**：验证多个组件协作时的数据流转与接口兼容性。

| 测试场景 | 验证要点 | 测试策略 |
|---------|---------|---------|
| **意图解析 → 候选搜索** | Coordinator 解析后能否正确调用 SerpAPI 并提取候选 | Mock SerpAPI 返回固定结果，验证候选列表结构完整 |
| **意图追问多轮合并** | 多轮补槽过程中不丢失历史地点、预算、日期和偏好 | Mock LLM/规则解析结果，验证 `prev_intent` 合并、追问优先级、追问上限默认日期 |
| **显式偏好闭环** | 匿名用户偏好保存、读取、清空与搜索合并 | Mock DB / TestClient，验证 upsert、`merge_sources`、`profile_used`、读取失败降级 |
| **三路 Agent 并行** | Price/Review/Visual 三个 Agent 并行执行后评分汇总 | Mock 三路 Agent 输出，验证 Coordinator 汇总逻辑与排序 |
| **RAG Ingestion → 检索** | 文档摄取后能否被正确检索命中 | 使用临时 ChromaDB，摄取测试文档，验证查询召回 |
| **REST API 全链路** | FastAPI 路由 → Agent → 返回结构 | 使用 `TestClient`，Mock Agent 层，验证 HTTP 响应格式 |
| **MCP 工具调用** | MCP Client 发送 JSON-RPC → Server 返回推荐结果 | 模拟 Stdio 通信，验证 `search_hotels` Tool 返回格式 |

**数据隔离**：每个测试使用独立的临时数据库 / 向量库（`pytest tmp_path`），测试间互不影响。

### 4.4 端到端测试 (E2E Tests)

**目标**：模拟真实用户操作，验证完整业务流程。

**场景 1：标准推荐流程**
- 输入："杭州西湖附近，预算 600，现代简约风，要有早餐"
- 验证：返回 Top 10 列表，每家包含 `price_score` / `review_score` / `visual_score` / `final_score` / 推荐理由
- 检查：所有推荐酒店价格 ≤ 600（硬约束不被违反）

**场景 2：模糊需求追问**
- 输入："帮我找个好酒店"（缺少地点、预算等关键信息）
- 验证：系统返回追问请求而非空推荐
- 检查：追问内容涵盖缺失的关键约束

**场景 2.5：匿名用户偏好闭环**
- 前置：同一浏览器生成 `anonymous_user_id`，保存预算 200-800、风格“现代简约”
- 输入："杭州酒店"
- 验证：搜索响应 `profile_used=true`，`merge_sources.budget_min/budget_max/style_preference=user_profile`
- 检查：推荐项 `matched_factors.user_profile` 可体现历史偏好命中；清空偏好后下次搜索不再使用旧画像

**场景 3：多约束冲突**
- 输入："上海陆家嘴五星级酒店，预算 200 以内"
- 验证：系统识别出价格与星级冲突，给出降级建议（如推荐四星或扩大预算范围）

**场景 4：零结果降级**
- 输入：极其冷门的地点或苛刻条件
- 验证：系统不返回空列表，而是给出降级推荐（放宽条件后的结果 + 提示信息）

**场景 5：MCP 工具端到端**
- 模拟 MCP Client 通过 Stdio 发送 `search_hotels` 调用
- 验证：返回符合 MCP 协议的 JSON-RPC 响应，content 数组包含结构化推荐

### 4.5 推荐质量回归测试

**目标**：建立量化基准，防止代码变更导致推荐质量下降。

- **Golden Test Set**：维护 20~50 组「查询 → 期望推荐特征」的标准测试对，涵盖不同城市、预算、场景。
- **评估指标**：
  - **约束满足率**：推荐结果中满足用户硬约束（预算、地点）的比例，目标 ≥ 95%
  - **排序稳定性**：同一查询多次执行，Top 3 结果的重叠率，目标 ≥ 80%
  - **评分合理性**：`final_score` 分布无异常偏斜（如全部集中在 90+ 或全部低于 30）
- **CI 集成**：每次 PR 合并前自动运行 Golden Test Set，分数低于基线则阻断合并。

---

## 5. 系统架构与模块设计

### 5.1 架构总览

```
                          ┌──────────────────┐
                          │   用户 (旅客)     │
                          └────────┬─────────┘
                                   │
                  ┌────────────────┼────────────────┐
                  ▼                                  ▼
         ┌──────────────┐                   ┌──────────────┐
         │  React Web   │                   │  MCP Client  │
         │  前端界面     │                   │ (Copilot等)  │
         └──────┬───────┘                   └──────┬───────┘
                │ HTTP REST                        │ Stdio/JSON-RPC
                └────────────────┬─────────────────┘
                                 ▼
         ┌──────────────────────────────────────────┐
         │           FastAPI 服务层                   │
         │    ┌─────────┐       ┌────────────┐      │
         │    │ REST API│       │ MCP Server │      │
         │    └────┬────┘       └─────┬──────┘      │
         └─────────┼──────────────────┼─────────────┘
                   └────────┬─────────┘
                            ▼
         ┌──────────────────────────────────────────┐
         │       Multi-Agent 编排层 (LangGraph)      │
         │                                           │
         │    Coordinator ──┬── Price Agent           │
         │                  ├── Review Agent          │
         │                  └── Visual Agent          │
         └──────────────────────────────────────────┘
                            │
         ┌──────────────────┼───────────────────────┐
         │           基础设施层                       │
         │  ┌────────┐ ┌────────┐ ┌──────────────┐  │
         │  │DashScope│ │ChromaDB│ │   SerpAPI    │  │
         │  │ LLM API│ │向量检索 │ │  搜索引擎     │  │
         │  └────────┘ └────────┘ └──────────────┘  │
         │  ┌────────┐ ┌────────────────────────┐   │
         │  │ MySQL  │ │    文件存储 (图片等)     │   │
         │  └────────┘ └────────────────────────┘   │
         └──────────────────────────────────────────┘
```

### 5.2 目录结构

```
hotel-advisor/
│
├── config/                              # 配置文件目录
│   ├── settings.yaml                    # 主配置文件
│   └── prompts/                         # Prompt 模板目录
│       ├── intent_parsing.txt           # 意图解析 Prompt
│       ├── price_extraction.txt         # 价格提取 Prompt
│       ├── review_summary.txt           # 评价总结 Prompt
│       ├── visual_analysis.txt          # 图片分析 Prompt
│       ├── recommendation_report.txt    # 推荐报告生成 Prompt
│       └── evidence_extract.txt         # 证据提炼 Prompt (Phase H 新增)
│
├── src/                                 # 源代码主目录
│   │
│   ├── api/                             # API 服务层
│   │   ├── __init__.py
│   │   ├── app.py                       # FastAPI 入口
│   │   ├── routes/                      # REST 路由
│   │   │   ├── search.py                # POST /search, POST /search/clarify
│   │   │   ├── hotels.py                # GET /hotels/{id}, /compare
│   │   │   └── users.py                 # GET/PUT /users/{id}/preferences
│   │   └── schemas/                     # 请求/响应数据模型 (Pydantic)
│   │       ├── search_schema.py
│   │       ├── hotel_schema.py
│   │       └── user_schema.py
│   │
│   ├── mcp_server/                      # MCP Server 层
│   │   ├── __init__.py
│   │   ├── server.py                    # MCP Server 入口 (Stdio Transport)
│   │   └── tools/                       # MCP Tools 定义
│   │       ├── search_hotels.py         # 主推荐工具
│   │       ├── compare_hotels.py        # 横向对比工具
│   │       └── get_hotel_detail.py      # 酒店详情工具
│   │
│   ├── agents/                          # Multi-Agent 编排层
│   │   ├── __init__.py
│   │   ├── coordinator.py               # Coordinator Agent (LangGraph 状态图)
│   │   ├── price_agent.py               # Price Agent — 比价分析
│   │   ├── review_agent.py              # Review Agent — 评价总结
│   │   ├── visual_agent.py              # Visual Agent — 视觉匹配
│   │   ├── state.py                     # Agent 共享状态定义 (TypedDict)
│   │   └── graph.py                     # LangGraph 图构建与编排
│   │
│   ├── skills/                          # 可插拔技能模块
│   │   ├── __init__.py
│   │   ├── base_skill.py                # Skill 抽象基类
│   │   ├── search_hotels_online.py      # 搜索引擎查酒店
│   │   ├── date_resolver.py             # 日期归一化（今天/明天/住几晚）
│   │   ├── intent_rules.py              # 规则优先意图识别
│   │   ├── extract_hotel_info.py        # 规则 + LLM 兜底提取结构化意图
│   │   ├── fetch_platform_prices.py     # 获取并过滤各平台过夜住宿价格
│   │   ├── calculate_price_score.py     # 性价比评分算法
│   │   ├── rag_search_reviews.py        # RAG 检索评价
│   │   ├── summarize_reviews.py         # LLM 总结评价
│   │   ├── fetch_room_images.py         # 获取房间图片
│   │   └── analyze_room_style.py        # Vision LLM 分析风格
│   │
│   ├── rag/                             # RAG 检索模块
│   │   ├── __init__.py
│   │   ├── ingestion.py                 # 文档摄取 Pipeline
│   │   ├── chunker.py                   # 文本切分
│   │   ├── embedder.py                  # Qwen Embedding 封装
│   │   ├── retriever.py                 # ChromaDB 检索封装
│   │   ├── bm25.py                      # BM25 稀疏检索 (Phase G 新增)
│   │   ├── fusion.py                    # RRF 融合 (Phase G 新增)
│   │   └── reranker.py                  # Reranker 精排 (Phase G 新增)
│   │
│   ├── pipeline/                        # 离线证据管道 (Phase H 新增)
│   │   ├── __init__.py
│   │   ├── evidence_card.py             # EvidenceCard 数据模型
│   │   ├── query_templates.py           # 搜索查询模板引擎
│   │   ├── batch_collector.py           # 批量采集编排器
│   │   ├── llm_extractor.py             # LLM 证据提炼器
│   │   ├── text_cleaner.py              # 文本清洗管线
│   │   ├── dedup.py                     # 三级去重引擎
│   │   ├── sampler.py                   # 分层采样器
│   │   ├── confidence.py                # 置信度打分器
│   │   ├── risk_flags.py                # 风险标签检测器
│   │   ├── evidence_ingestion.py        # 证据入库管线
│   │   ├── audit_log.py                 # 审计日志
│   │   ├── expiration.py                # 软/硬过期管理
│   │   └── run_offline.py               # 离线管线主入口
│   │
│   ├── libs/                            # 外部服务抽象层 (可插拔)
│   │   ├── __init__.py
│   │   ├── llm/                         # LLM 抽象
│   │   │   ├── base_llm.py              # LLM 抽象基类
│   │   │   ├── qwen_llm.py              # Qwen3-Max 实现
│   │   │   └── qwen_vision.py           # Qwen-VL-Max 实现
│   │   ├── search/                      # 搜索引擎抽象
│   │   │   ├── base_search.py           # 搜索抽象基类
│   │   │   └── serpapi_search.py        # SerpAPI 实现
│   │   └── db/                          # 数据库抽象
│   │       ├── mysql_client.py          # MySQL 连接与操作
│   │       └── models.py               # SQLAlchemy ORM 模型
│   │
│   └── core/                            # 核心数据类型与工具
│       ├── __init__.py
│       ├── types.py                     # 核心数据类型 (Hotel/Score/Recommendation)
│       ├── settings.py                  # 配置加载与校验
│       ├── scoring.py                   # 综合评分加权算法
│       ├── session.py                   # 会话存储抽象 + InMemory 实现
│       └── memory.py                    # 会话记忆管理器 (Phase F 新增)
│
├── data/                                # 数据目录
│   ├── documents/                       # RAG 源文档 (评价/攻略)
│   ├── evidence/                        # 离线证据数据 (Phase H 新增)
│   │   ├── seed_hotels/                 # 种子酒店清单 (城市/商圈/酒店)
│   │   └── audit_logs/                  # 审计日志归档
│   ├── chroma/                          # ChromaDB 向量库
│   └── images/                          # 缓存的酒店图片
│
├── tests/                               # 测试目录
│   ├── unit/                            # 单元测试
│   ├── integration/                     # 集成测试
│   ├── e2e/                             # 端到端测试
│   └── fixtures/                        # 测试数据
│
├── scripts/                             # 脚本目录
│   ├── ingest_reviews.py                # 评价/攻略数据摄取脚本
│   ├── run_evidence_pipeline.py         # 证据管道执行脚本 (Phase H 新增)
│   ├── search.py                        # 命令行搜索测试脚本
│   └── start_server.py                  # 服务启动脚本
│
├── frontend/                            # React 前端 (独立目录)
│   ├── package.json
│   └── src/
│
├── main.py                              # 后端服务启动入口
├── pyproject.toml                       # Python 项目配置
├── requirements.txt                     # 依赖列表
├── docker-compose.yml                   # Docker 编排
└── README.md                            # 项目说明
```

### 5.3 模块说明

#### 5.3.1 API 服务层

| 模块 | 职责 | 关键技术点 |
|------|------|----------|
| `app.py` | FastAPI 主入口，注册路由和中间件 | FastAPI, CORS, 异常处理 |
| `routes/search.py` | 搜索推荐接口 | 调用 Coordinator Agent，流式返回 |
| `routes/hotels.py` | 酒店详情与对比接口 | 聚合多源数据 |
| `routes/users.py` | 匿名用户显式偏好与历史 | `anonymous_user_id`, MySQL upsert, 清空偏好 |
| `schemas/*` | Pydantic 数据模型 | 请求校验，响应序列化 |

#### 5.3.2 MCP Server 层

| 模块 | 职责 | 关键技术点 |
|------|------|----------|
| `server.py` | MCP Server 入口，Stdio Transport | Python MCP SDK |
| `tools/search_hotels.py` | 主推荐工具 | 调用 Coordinator，返回 Top 10 |
| `tools/compare_hotels.py` | 横向对比工具 | 多酒店并列比较 |
| `tools/get_hotel_detail.py` | 酒店详情工具 | 跨平台比价 |

#### 5.3.3 Multi-Agent 编排层

| 模块 | 职责 | 关键技术点 |
|------|------|----------|
| `coordinator.py` | 协调者 Agent：规则/LLM 意图解析→偏好合并→分发→汇总→Top 10 | LangGraph StateGraph, 日期上下文, Qwen3-Max, `merge_sources` |
| `price_agent.py` | 比价 Agent：完整日期下多平台价格采集对比 | SerpAPI + Qwen3-Max, 日期前置校验 |
| `review_agent.py` | 评价 Agent：RAG 检索 + 评价总结 | ChromaDB + Qwen3-Max |
| `visual_agent.py` | 视觉 Agent：图片获取 + 风格匹配 | SerpAPI + Qwen-VL-Max |
| `state.py` | Agent 共享状态定义 | TypedDict, 候选列表/评分/报告/会话记忆 |
| `graph.py` | LangGraph 图构建 | 节点注册, 并行分支, 汇总节点 |

#### 5.3.7 会话记忆模块 (Phase F 新增)

| 模块 | 职责 | 关键技术点 |
|------|------|----------|
| `core/session.py` | 会话存储抽象 + InMemory 实现 | 抽象接口, RLock 线程安全, TTL 过期 |
| `core/memory.py` | 会话记忆管理器 | 滑动窗口截断, 摘要生成, history prompt 构建 |

**核心数据模型**：

| 模型 | 字段 | 说明 |
|------|------|------|
| `Message` | role, content, timestamp, metadata | 单条对话消息（user/assistant） |
| `ConversationHistory` | session_id, messages, latest_intent, latest_results | 会话完整记忆体 |
| `MemoryManager` | load, save, truncate, append_*, build_history_prompt | 记忆读写与截断管理器 |

**设计约束**：
- 记忆模块异常**不阻断主搜索流程**，最多降级为无记忆的单轮搜索
- 滑动窗口 K=3（保留最近 3 轮 / 6 条消息），assistant 消息只存摘要（≤100 tokens）
- 复用 `SessionStore` 存储，Phase 1 零新依赖；Phase 2 可切换 Redis

##### Query State 会话缓存边界

`_query_cache` 不再作为 `search.py` 的模块级全局 dict 单独维护。搜索执行产生的临时状态统一写入当前 `SessionStore`，key 规范为 `query:{query_id}`，与 `conversation_history`、`hotel:{hotel_id}` 共享同一 session 生命周期。

| 数据 | 存放位置 | 说明 |
|------|---------|------|
| 当前搜索执行状态 | `SessionStore["query:{query_id}"]` | 供 `/api/search/clarify` 读取上一轮 `parsed_intent`、`clarify_count`、`conversation_history` |
| 当前推荐结果 | `SessionStore["query:{query_id}"]` | 供 `/api/recommendations/{query_id}` 在当前 session 内读取 |
| 对话历史与最近意图 | `SessionStore["conversation_history"]` | 由 `MemoryManager` 管理 |
| 当前 session 酒店详情 | `SessionStore["hotel:{hotel_id}"]` | 供详情、比价、横向对比复用 |
| 公共酒店基础信息 / BM25 索引 / RAG 索引 | 不放 `SessionStore` | 属于公共数据或索引缓存，不随用户 session 生命周期清理 |

设计约束：
- `query_id` 只在当前 `X-Session-Id` 边界内有效，避免跨用户读取临时推荐状态。
- `/api/search/clarify` 和 `/api/recommendations/{query_id}` 必须携带同一个 `X-Session-Id`；缺失或 session 过期时返回 404。
- `SessionStore` TTL 统一管理 query state、conversation history 和 hotel cache，避免局部状态残留。
- 当前实现仍使用 `InMemorySessionStore`；未来替换 Redis 时保持 `SessionStore` 接口不变，业务路由不直接依赖 Redis 客户端。

##### SessionStore 生命周期与容量边界

`InMemorySessionStore` 需要承担完整的会话临时状态生命周期，不能只是简单 dict。当前默认策略：

| 参数 | 默认值 | 目的 |
|------|--------|------|
| `DEFAULT_TTL` | 30 分钟 | 会话临时状态统一过期 |
| `DEFAULT_CLEANUP_INTERVAL` | 60 秒 | 读写时触发过期 key 主动清理 |
| `DEFAULT_MAX_SESSIONS` | 1000 | 防止 session 总量无限增长 |
| `DEFAULT_MAX_KEYS_PER_SESSION` | 200 | 防止单 session key 无限增长 |
| `DEFAULT_MAX_QUERIES_PER_SESSION` | 10 | 防止历史 query 状态堆积 |
| `DEFAULT_MAX_HOTELS_PER_SESSION` | 100 | 防止单 session 酒店详情堆积 |

支持的清理能力：
- `clear_session(session_id)`：删除整个 session。
- `delete_prefix(session_id, prefix)`：删除某个 session 下同类 key，例如 `query:`。

##### 酒店缓存边界

酒店缓存分为两层：

| 层级 | key / 变量 | 允许保存 | 不允许保存 |
|------|------------|----------|------------|
| Session 酒店上下文 | `SessionStore["hotel:{hotel_id}"]` | 当前会话搜索到的酒店对象、当前查询价格、供详情/比价/对比复用的数据 | 跨 session 复用 |
| 公共酒店缓存 | `_public_hotel_cache`（兼容别名 `_hotel_cache`） | 公共/静态酒店基础信息、测试种子数据 | 推荐理由、排序、match score、用户偏好解释、query context |

`cache_hotel(session_id, hotel_id, data)` 只写当前 session，不再顺手污染全局酒店缓存；`cache_hotel(hotel_id, data)` 仅用于公共/测试种子缓存。

##### 匿名用户显式偏好边界

用户偏好不是 session 临时状态，而是基于匿名用户 ID 的显式用户数据。当前项目没有登录系统，因此本期使用前端生成并持久化到 `localStorage` 的 `anonymous_user_id` 识别同一浏览器用户。

```text
anonymous_user_id = anon_{uuid}
```

约束：
- `anonymous_user_id` 必须由随机 UUID 生成，并以 `anon_` 开头。
- 后端校验 `user_id`：必须以 `anon_` 开头，总长度不超过 80，不允许包含姓名、手机号、邮箱等个人信息。
- 匿名用户 ID 只用于偏好读取、保存和搜索意图合并，不作为登录态、权限凭证或真实身份。
- 换浏览器、换设备或清除 localStorage 后，会生成新的匿名用户 ID，不能自动读取旧画像。
- 本期不提供用户列表、批量查询、用户管理后台、跨设备识别、登录用户 ID 与匿名用户 ID 合并。

偏好保存必须以 MySQL 为权威数据源：

```text
GET /api/users/{user_id}/preferences
PUT /api/users/{user_id}/preferences
DELETE /api/users/{user_id}/preferences
```

读流程：

```text
前端读取 anonymous_user_id
-> GET /api/users/{user_id}/preferences
-> 有偏好则回填表单
-> 无偏好则返回 preferences = null，由前端使用默认表单值
-> 读取失败时前端展示读取失败提示或保留默认表单值
```

写流程：

```text
前端提交 anonymous_user_id + 偏好字段
-> 后端校验 user_id 与偏好字段
-> 后端对 user_preferences 执行 upsert
-> 成功返回 success + updated_at
-> 失败必须返回错误，前端展示“保存失败，请稍后重试”
```

清空流程：

```text
DELETE /api/users/{user_id}/preferences
-> 物理删除该匿名用户的显式偏好
-> 前端表单恢复默认值
-> localStorage 中的 anonymous_user_id 可以保留
```

与旧设计冲突的优化：偏好保存失败时不允许降级写入内存 cache 后显示成功；内存 cache 只能作为读取性能优化或测试辅助，不能作为正常写入成功依据。

#### 5.3.11 用户显式偏好闭环模块

| 模块 | 职责 | 关键技术点 |
|------|------|----------|
| `core/preference_service.py` | 读取、保存、清空匿名用户显式偏好 | user_id 校验, MySQL upsert, 物理删除, DB 异常日志 |
| `core/profile_merge_service.py` | 合并本次搜索意图、显式用户画像和系统默认值 | `current_query > user_profile > default`, `merge_sources`, `profile_used` |
| `routes/users.py` | 偏好 API | GET/PUT/DELETE, 保存失败显式报错 |
| `routes/search.py` | 搜索前注入用户画像 | 校验 `user_id`, 读取偏好失败降级搜索, 返回 `profile_error` |
| `frontend/src/lib/session.ts` | 匿名用户 ID 生成与读取 | `localStorage`, `anon_{uuid}` |
| `frontend/src/pages/Preferences.tsx` | 偏好页 | 读取回填, 保存, 清空, 上次保存时间, 错误提示 |

合并优先级：

```text
current_query > explicit_user_profile > default
```

合并结果必须返回：

```json
{
  "merged_intent": {
    "budget_min": 200,
    "budget_max": 800,
    "style_preference": "modern"
  },
  "merge_sources": {
    "budget_min": "user_profile",
    "budget_max": "user_profile",
    "style_preference": "user_profile"
  },
  "profile_used": true
}
```

`merge_sources` 是推荐解释的依据：来源为 `current_query` 的字段描述为“符合本次搜索条件”，来源为 `user_profile` 的字段描述为“命中已保存偏好”。不得把本次搜索输入误说成历史偏好。

#### 5.3.4 Skills 层

| 模块 | 归属 Agent | 关键技术点 |
|------|-----------|----------|
| `date_resolver.py` | Coordinator | 相对日期归一化、晚数推导、Prompt 日期上下文 |
| `intent_rules.py` | Coordinator | 简单高置信输入规则抽取、追问短回答解析 |
| `search_hotels_online.py` | Coordinator | SerpAPI 调用 + 候选结构化解析（不写 prices） |
| `extract_hotel_info.py` | Coordinator | 规则优先 + Qwen3-Max 兜底 + JSON 校验 |
| `fetch_platform_prices.py` | Price Agent | 多平台并发价格获取、完整日期校验、非过夜价格过滤 |
| `calculate_price_score.py` | Price Agent | 性价比评分规则算法 |
| `rag_search_reviews.py` | Review Agent | ChromaDB 语义检索 |
| `summarize_reviews.py` | Review Agent | Qwen3-Max 多维度评价总结 |
| `fetch_room_images.py` | Visual Agent | SerpAPI Images 图片获取 |
| `analyze_room_style.py` | Visual Agent | Qwen-VL-Max 风格分析 |

#### 5.3.5 RAG 模块

| 模块 | 职责 | 关键技术点 |
|------|------|----------|
| `ingestion.py` | 评价/攻略文档摄取 Pipeline | 文件读取→切分→Embedding→存储 |
| `chunker.py` | 文本切分 | RecursiveCharacterTextSplitter |
| `embedder.py` | Qwen Embedding 封装 | DashScope text-embedding-v3 |
| `retriever.py` | ChromaDB 检索封装 | 语义检索 + metadata 过滤 |

#### 5.3.8 RAG 混合检索模块 (Phase G 新增)

| 模块 | 职责 | 关键技术点 |
|------|------|----------|
| `bm25.py` | BM25 稀疏检索 | 中文分词 + BM25 算法 + 集合级索引缓存 |
| `fusion.py` | RRF 融合 | Reciprocal Rank Fusion（k=60）+ 去重 |
| `reranker.py` | Reranker 精排 | DashScope gte-rerank API + 失败降级 |
| `permissions.py` | RAG metadata 权限过滤 | 统一生成 `where` filter + 内存防御过滤 + 缺字段默认拒绝 |

**检索链路升级**：query → metadata 权限过滤 → 稠密 Top 20 + 稀疏 Top 20 → RRF 融合 Top 20 → Reranker 前防御过滤 → Reranker 精排 → Top 5

**设计约束**：
- `hybrid_query()` 为新增方法，保留原 `query()` 不变（向后兼容）
- dense 与 BM25 两路都必须执行同一份 metadata filter，BM25 不允许从全量索引绕过权限
- Reranker 在两集合候选合并后统一执行（避免跨集合分数不可比）
- 进入 Reranker / LLM 前必须只保留已授权 chunk；缺少权限 metadata 的 chunk 默认不可检索
- 任何环节失败均有降级方案，不阻断 Review Agent
- 详细规格见 [Review RAG 混合检索优化 Spec](../skills/review_rag_hybrid_search_spec.md)

#### 5.3.9 离线证据管道模块 (Phase H 新增)

> 详细规格见 [评价证据管道 Spec](../skills/deep-research-report.md)

**核心理念**：将"酒店评论数据"重新定义为"酒店评价证据数据"，建立**可追溯、可清洗、可抽样、可审计**的证据管道。通过 Search API 批量采集公开评价信息，经 LLM 提炼、清洗去重、质量打分后入库 ChromaDB，为 Review Agent 在线检索提供高质量证据。

##### 数据模型：EvidenceCard

| 模块 | 职责 | 关键技术点 |
|------|------|----------|
| `pipeline/evidence_card.py` | 评价证据卡数据模型（25+ 字段） | Pydantic 模型, canonical_hash, confidence, risk_flags |

**核心字段**：

| 字段 | 类型 | 必填 | 说明 |
|------|------|:---:|------|
| `evidence_id` | string | 是 | 全局唯一 ID (UUID) |
| `hotel_uid` | string | 是 | 酒店统一主键（名称+地址哈希） |
| `hotel_name` / `city` / `district` | string | 是 | 酒店名称 / 城市 / 商圈 |
| `source_tier` | enum | 是 | `search_api` / `public_guide` / `user_upload` / `manual_verification` / `licensed` |
| `source_platform` | string | 是 | 如 `serpapi_google_search`, `public_travel_guide` |
| `source_url` | string | 是 | 来源链接（必填不可为空） |
| `source_decl` | string | 是 | 来源性质声明（如"由 Search API 公开摘要提炼，非 OTA 原始评论全文"） |
| `evidence_text` | string | 是 | 证据正文，25~90 汉字摘要优先 |
| `dimension` | array | 是 | `location` / `service` / `hygiene` / `facility` / `noise` / `breakfast` / `value` / `traffic` / `family` / `business` |
| `sentiment` | enum | 是 | `positive` / `negative` / `mixed` / `neutral` |
| `confidence` | float | 是 | 0~1，六因子加权 |
| `risk_flags` | array | 否 | 风险标签集合 |
| `canonical_hash` | string | 是 | 规范化文本哈希（用于去重） |
| `is_summary` | bool | 是 | 是否为摘要（默认 true） |
| `collected_at` | datetime | 是 | 采集时间 |
| `review_time_hint` | string | 否 | 如"近90天""未知""2025Q4" |

##### 离线采集层

| 模块 | 职责 | 关键技术点 |
|------|------|----------|
| `pipeline/query_templates.py` | 搜索查询模板引擎 | 10 类模板（发现/品牌/负面/维度/场景型），城市→商圈→酒店三级生成 |
| `pipeline/batch_collector.py` | 批量采集编排器 | provider semaphore + city semaphore + exponential backoff + jitter，复用 `BaseSearch` 抽象 |

**查询模板**：

| 模板类型 | 模板示例 |
|---------|---------|
| 发现型 | `{城市} {商圈} 酒店 推荐` |
| 品牌型 | `{酒店名} 评价` |
| 负面型 | `{酒店名} 差评` |
| 维度型 | `{酒店名} 卫生` / `{酒店名} 隔音` / `{酒店名} 早餐` / `{酒店名} 位置` / `{酒店名} 服务` |
| 场景型 | `{酒店名} 亲子` / `{酒店名} 商务 出差` |

**采集范围（MVP 默认阈值）**：

| 层级 | 默认范围 | 说明 |
|------|------:|------|
| 城市数 | 1–2 | 先做样板城市 |
| 商圈数/城市 | 3–5 | 只做核心需求区 |
| 酒店数/商圈 | 20–30 | 足够形成测试集 |
| 候选片段/酒店 | 20–50 | Search API + 公开攻略 |
| 证据入库量/酒店 | 10–30 | 热门酒店可上调至 50 |
| 最终喂给 LLM/酒店 | 5 | 控制上下文与延迟 |

**并发与频率控制**：`provider_concurrency=3`、`city_concurrency=2`、`max_retry=3`、`base_backoff_ms=800`、`jitter=0.2`

##### LLM 提炼层

| 模块 | 职责 | 关键技术点 |
|------|------|----------|
| `pipeline/llm_extractor.py` | LLM 证据提炼器 | Qwen3-Max 结构化提取 + JSON 校验 + 失败重试 + 人工审核队列 fallback |

**提取约束**：
- 每条证据必须保留 `source_url` + `source_decl`
- `evidence_text` 为总结性表达，25~90 汉字
- 遇到广告/引流/模板化短句直接丢弃或标记低 confidence
- 必须保留正面与负面信息，不能只抽好评
- 输出必须为严格 JSON，解析失败整批重试；连续两次失败进入人工审核队列

##### 清洗层

| 模块 | 职责 | 关键技术点 |
|------|------|----------|
| `pipeline/text_cleaner.py` | 文本清洗管线 | 去 HTML、全半角统一、酒店别名统一、广告过滤、短评过滤（<12 汉字）、模板句过滤 |
| `pipeline/dedup.py` | 三级去重引擎 | `raw_hash` 精确去重 → `canonical_hash` 规范化去重 → 语义近重复去重 |
| `pipeline/sampler.py` | 分层采样器 | 时间/情绪/维度/来源/信息密度/可信度 六维配额控制 |

**分层采样默认配额**：

| 采样维度 | 默认配额 |
|---------|---------|
| 时间 | 近 90 天 ≥40%，90~365 天 ≤40%，超 365 天 ≤20% |
| 情绪 | 正向 40~50%，负向 25~35%，中性/混合 15~25% |
| 维度 | location/service/hygiene/facility/noise/breakfast 六大维度必须覆盖 |
| 来源 | 任一单一来源不超过 70% |

##### 质量评估层

| 模块 | 职责 | 关键技术点 |
|------|------|----------|
| `pipeline/confidence.py` | 置信度打分器 | 证据级六因子 + 酒店级五因子 |
| `pipeline/risk_flags.py` | 风险标签检测器 | 9 种 risk_flag 检测 |

**证据级 confidence**：

```
confidence = 0.25×source_reliability + 0.20×recency_score + 0.15×detail_score
           + 0.15×cross_source_score + 0.15×anti_spam_score + 0.10×metadata_complete_score
```

**酒店级 review_confidence**：

```
review_confidence = 0.35×avg_top_evidence_confidence + 0.20×evidence_count_score
                  + 0.15×source_diversity_score + 0.15×recency_coverage_score
                  + 0.15×(1 - spam_ratio)
```

**risk_flags**：

| risk_flag | 触发条件 |
|-----------|---------|
| `source_missing_url` | 缺失来源链接 |
| `source_single_platform` | 某酒店证据 80%+ 来自同一平台 |
| `evidence_count_low` | 有效证据少于 8 条 |
| `stale_data` | 近 365 天内证据比例不足 |
| `suspected_template` | 高相似短句占比过高 |
| `recent_negative_spike` | 近 90 天负面占比明显高于历史 |
| `conflicting_evidence` | 同维度正负结论冲突明显 |
| `manual_only` | 主要依赖人工核验，缺少独立来源印证 |
| `upload_unverified` | 来自用户上传但无充分声明或证据链 |

##### 入库与审计层

| 模块 | 职责 | 关键技术点 |
|------|------|----------|
| `pipeline/evidence_ingestion.py` | 证据入库管线 | 短卡不切分 / 长文 `RecursiveCharacterTextSplitter` 切分 → Embedding → ChromaDB |
| `pipeline/audit_log.py` | 审计日志 | `run_id` / `provider` / `query_template` / `prompt_version` / `qa_status` / `operator_id` |
| `pipeline/expiration.py` | 软/硬过期管理 | 按 `source_tier` 和 `collected_at` 标记过期状态 |
| `pipeline/run_offline.py` | 离线管线主入口 | 串联全链路：查询生成 → 采集 → 提炼 → 清洗 → 采样 → 打分 → 入库 → 审计 |

**向量库 Schema (Phase H 新增集合)**：

| 集合名 | 文档内容 | 关键元数据 |
|--------|---------|----------|
| `hotel_review_evidence` | 单条评价证据卡或其短切片 | `hotel_uid`, `hotel_id`, `city`, `district`, `dimension`, `sentiment`, `confidence`, `source_tier`, `source_platform`, `source_url`, `canonical_hash`, `collected_at`, `status`, `visible_to_user`, `visible_to_admin`, `rag_scope` |
| `travel_guide_evidence` | 景区/商圈/住宿攻略切片 | `city`, `district`, `travel_scene`, `source_url`, `source_tier`, `confidence`, `status`, `visible_to_user`, `visible_to_admin`, `rag_scope` |
| `audit_shadow_corpus` | 调试与重跑用影子样本 | `run_id`, `provider`, `prompt_version`, `qa_status`, `status`, `visible_to_admin` |

> 现有 `hotel_reviews` 和 `travel_guides` 集合**保留不变**，Phase H 新集合与之并存。在线检索优先查询证据集合，无结果时降级为原集合。

**RAG metadata 权限字段（本轮新增）**：

| 字段 | 类型 | 说明 |
|------|------|------|
| `status` | string | 仅 `active` 可被检索 |
| `visible_to_user` | bool | 普通用户是否可检索 |
| `visible_to_admin` | bool | 管理员是否可检索 |
| `rag_scope` | string | RAG 使用场景，可选叠加过滤 |
| `hotel_id` | string | 酒店级过滤键；证据集合中默认等同 `hotel_uid` |

规则：所有 RAG 查询必须由 `src/rag/permissions.py` 生成统一 metadata filter；dense、BM25、hybrid 合并后、Reranker 前均不得处理未授权 chunk。缺少权限字段的旧 chunk 默认不可检索，需要 backfill 后再进入线上权限检索。

**入库参数优化 (Phase H)**：

| 参数 | Phase G 值 | Phase H 值 | 说明 |
|------|-----------|-----------|------|
| `chunk_size` | 500 | 380 | 短证据卡不切分，仅长文档使用 |
| `chunk_overlap` | 50 | 60 | 增加上下文保留 |
| `splitter` 分隔符 | 默认 | 增加 `。` `，` `、` | 中文专用分隔符避免切碎语义 |
| `rerank_top_k` | 5 | 8 | 精排后留更多候选 |
| `final_top_k` | — | 5 | 新增：最终喂给 LLM 的证据数 |
| Embedding 升级路径 | `text-embedding-v3` | `text-embedding-v4 + Batch` | 新环境优先，便于大批量离线处理 |
| Reranker 升级路径 | `gte-rerank` | `qwen3-rerank` | 官方推荐迁移 |

**合规硬规则**：
- **禁止**批量爬取 OTA 原始评论全文
- **禁止**绕过登录、验证码、接口签名或反爬机制
- 所有入库证据**必须**保留 `source_url` 和 `source_decl`
- 用户上传数据**必须**附带来源声明与使用声明
- 人工核验只允许产出"研究者总结"，不允许直接复制成长原文

**监控与更新策略**：

| 主题 | 默认策略 |
|------|---------|
| 软过期 | Search API 证据 30 天；人工核验 60 天；公开攻略 180 天 |
| 硬过期 | Search API 证据 90 天；人工核验 180 天；公开攻略 365 天 |
| 增量更新 | 热门城市/酒店每日；普通酒店每周；长尾酒店每月 |
| 关键指标 | `traceability_coverage`, `parse_success_rate`, `dedupe_drop_rate`, `low_confidence_ratio`, `stale_ratio`, `retrieval_hit_at_5` |
| 风险告警 | `traceability_coverage<100%`、`low_confidence_ratio>30%`、`stale_ratio>20%` |

#### 5.3.10 意图识别 V2 详细设计 (Intent Recognition V2)

> 详细规格见 [意图识别 V2 Spec](../skills/intent_recognition_v2_spec.md)

**核心理念**：从纯 LLM 单通道解析升级为"规则优先 + LLM 兜底 + 日期归一化 + 多轮合并 + 价格前置校验"的分层管道，提升准确率、降低 LLM 调用成本、增强鲁棒性。

**V2 处理链路**：
```text
用户输入
-> 读取会话状态和历史 intent
-> 注入当前日期/时区上下文
-> 规则快速匹配
-> 未命中规则再调用 LLM
-> JSON/Schema 校验
-> 合并历史 intent
-> 判断核心字段完整性
-> 针对性追问或分发业务模块
```

**增量边界**：
- 不实现下单、支付或 OTA 交易闭环
- 不改造 Phase H 证据库离线管道
- 不重设计完整 LangGraph 拓扑
- 不引入新的第三方日期解析库
- 不依赖、不查看、不修改 `INTENT_OPTIMIZATION_SPEC.md`

##### ParsedIntent V2 扩展字段

在现有 `ParsedIntent` 基础上新增：

| 字段 | 类型 | 说明 |
|------|------|------|
| `nights` | `Optional[int]` | 入住晚数（可由用户提供或推导） |
| `room_count` | `Optional[int]` | 房间数（默认 1） |
| `exclude_hourly_room` | `bool` | 是否排除钟点房（默认 True） |
| `price_mode` | `str` | 价格模式（默认 `overnight_only`） |
| `intent_kind` | `str` | 意图类型（默认 `hotel_search`） |
| `parse_source` | `str` | 解析来源：`rule` / `llm` / `merged` |
| `date_source` | `str` | 日期来源：`user_input` / `session_intent` / `system_default_after_clarify_limit` / `unknown` |

##### 完整性分层

V2 区分三种完整性等级，用于控制下游分发：

| 等级 | 条件 | 允许的操作 |
|------|------|-----------|
| `can_search_candidates` | `location` 存在 | 候选搜索（仅结构化信息，不含价格） |
| `can_run_full_recommendation` | `location` + `check_in` + (`check_out` 或 `nights`) | 完整推荐流程 |
| `can_fetch_prices` | `location` + `check_in` + `check_out` | 价格查询（Price Agent 执行条件） |

`is_complete` 定义为完整推荐条件：`location + check_in + (check_out 或 nights)`。

若存在 `nights` 但无 `check_out`，系统必须推导：`check_out = check_in + nights`。

##### 默认值填充规则

默认值只能在核心字段完整后填充：

| 字段 | 默认值 | 说明 |
|------|--------|------|
| `guests` | `2` | 用户未指定时 |
| `room_count` | `1` | 用户未指定时 |
| `exclude_hourly_room` | `true` | 始终排除钟点房 |
| `price_mode` | `overnight_only` | 只取过夜住宿价格 |
| `budget_min/max` | 不默认 | 必须由用户显式提供 |
| `check_in/check_out` | 默认不填；追问达到上限后例外 | 常规情况下必须由用户显式提供或由 `nights` 推导；若已有地点且连续 2 轮仍未补齐日期，系统可临时默认 `Asia/Shanghai` 今天入住、明天离店，并标记 `date_source=system_default_after_clarify_limit` |

##### 日期解析器支持表达

`src/skills/date_resolver.py` 基于 `Asia/Shanghai` 当前日期解析以下表达（仅使用 Python 标准库）：

| 输入表达 | 解析规则 |
|---------|---------|
| `今天` | 当日日期 |
| `明天` / `后天` | 当日 +1 / +2 |
| `周X` / `本周X` | 本周未过去的该天 |
| `下周X` | 下周该天 |
| `这周末` / `本周末` | 最近的周六 |
| `下周末` | 下周六 |
| `X月X日` / `X.X` | 当年该日期；若已过则滚动到下一年 |
| `X月X日到X月X日` | 入住 + 离店日期对 |
| `住一晚` / `住N晚` | 设置 `nights=N` |

**日期上下文注入格式**（提供给 LLM Prompt）：
```text
当前日期：2026-05-28
当前时区：Asia/Shanghai
今天=2026-05-28
明天=2026-05-29
后天=2026-05-30
本周末=2026-05-30
下周末=2026-06-06
```

**职责边界**：
- 使用 `Asia/Shanghai` 当前日期作为相对日期参考
- 将常见中文相对日期转换为 ISO 日期
- 支持由 `check_in + nights` 推导 `check_out`
- 为 LLM fallback 提供当前日期上下文
- 仅使用 Python 标准库实现

##### 规则引擎槽位抽取

`src/skills/intent_rules.py` 规则优先处理高置信输入：

**优先处理的高置信输入示例**：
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

| 槽位 | 抽取规则 |
|------|---------|
| `location` | 城市词典 + 常见区域/地标后缀匹配 |
| `check_in/check_out` | 日期解析器结果 |
| `nights` | 正则：`住一晚` / `住两晚` / `住N晚` |
| `budget_max` | 正则：`200元`、`200以内`、`不超过300`、`300以下` |
| `budget_min~max` | 正则：`200到400`、`200-400`、`200~400` |
| `scenario` | 关键词：`出差→business`、`带孩子/亲子→family`、`情侣/约会→couple`、`便宜/性价比→budget` |
| `extra_requirements` | 关键词：`含早`、`近地铁`、`免费停车`、`江景`、`安静` |

**追问短回答规则**（用户输入明显为追问补充时，仅填充对应字段）：

| 用户输入 | 填充行为 |
|---------|---------|
| `今天` / `明天` | 仅填 `check_in` |
| `住一晚` / `住两晚` | 仅填 `nights` |
| `南昌` | 仅填 `location` |
| `不限预算` / `预算不限` | 清空 `budget_min` 和 `budget_max` |

规则命中时 `parse_source = "rule"`，合并后 `parse_source = "merged"`。

##### LLM 兜底协议

**Prompt 占位符**：`{date_context}` / `{previous_intent}` / `{user_input}`

**Prompt 内容约束**（必须体现在 `config/prompts/intent_parsing.txt` 中）：
- 明确注入当前日期、时区，以及 `今天` / `明天` / `后天` / `本周末` 等相对日期映射，禁止 LLM 自行假设当前日期。
- 明确输出 JSON Schema，字段名、类型、枚举值必须与 `ParsedIntent` 保持一致，禁止输出 Markdown、解释文字或多段 JSON。
- 明确合法枚举值：`scenario`、`intent_kind`、`price_mode`、`parse_source` 等字段不得产生未定义值。
- 明确禁止凭空补全地点、入住日期、离店日期、晚数、预算；用户未提供且历史 intent 中不存在时必须返回 `null`。
- 明确多轮补槽规则：短回答如 `今天`、`住一晚`、`不限预算` 只能补充或覆盖对应字段，不能清空历史中仍有效的地点、预算和偏好。
- 提供日期缺字段、多轮补充、非法 JSON 降级的示例，确保开发者能直接按 Prompt 约束实现和测试。

**JSON 输出协议**（LLM 必须只输出 JSON）：
```json
{
  "location": null, "check_in": null, "check_out": null,
  "nights": null, "budget_min": null, "budget_max": null,
  "guests": null, "room_count": null, "style_preference": null,
  "scenario": "unknown", "extra_requirements": [],
  "intent_kind": "hotel_search",
  "needs_clarification": false, "missing_fields": [], "clarify_question": null
}
```

**P0 校验**（JSON 解析成功后必须校验）：
- 日期字段必须是 `YYYY-MM-DD`
- `check_out` 必须晚于 `check_in`
- `nights` 必须为正整数
- 预算必须非负
- `scenario` 必须是合法 `TravelScenario` 枚举值
- `extra_requirements` 必须是数组
- 非法字段丢弃，不信任

**JSON 失败处理**：
1. 去除 markdown 代码块重试
2. 正则提取文本中第一个 JSON 对象
3. 仍失败 → 返回开放式澄清，**不得继续分发**到搜索或价格模块
4. 记录 `intent.json_parse_failed` 结构化日志

##### 多轮合并策略

合并发生在规则/LLM 解析之后、完整性判断之前：

**默认合并**：新输入非空字段覆盖历史字段；空字段沿用历史；`extra_requirements` 合并去重。

**明确替换**：

| 表达 | 行为 |
|------|------|
| `换成杭州` / `改成杭州` / `去杭州` | 覆盖 `location` |
| `改成明天` / `换到周五` | 覆盖 `check_in`，已有 `nights` 时重算 `check_out` |
| `住两晚` | 覆盖 `nights`，已有 `check_in` 时重算 `check_out` |
| `预算300` / `300以内` | 覆盖 `budget_max` |

**清空字段**：

| 表达 | 行为 |
|------|------|
| `不限预算` / `预算不限` / `不管价格` | 清空 `budget_min` 和 `budget_max` |
| `不要早餐` / `不需要含早` | 移除早餐相关 `extra_requirements` |
| `不要近地铁` | 移除近地铁相关 `extra_requirements` |

**日期联动重算**：
- `check_in` 变化且已有 `nights` → `check_out = new_check_in + nights`
- `nights` 变化且已有 `check_in` → `check_out = check_in + new_nights`

##### 追问策略

**缺失字段优先级**：① `location` → ② `check_in` → ③ `check_out` 或 `nights`

| 缺失场景 | 追问话术 |
|---------|---------|
| 无地点 | `请问您打算在哪个城市或区域入住？` |
| 无入住日期 | `请问您计划哪天入住？` |
| 无离店/晚数 | `请问您住几晚，或哪天离店？` |
| JSON 解析失败 | `抱歉，我没能理解您的酒店需求。您可以告诉我城市、入住日期和住几晚吗？` |

**端到端追问示例**：
```text
用户：南昌200元酒店
系统：请问您计划哪天入住？

用户：今天
系统：请问您住几晚，或哪天离店？

用户：住一晚
系统：进入搜索和推荐流程
```

该示例必须保证第二轮和第三轮只补充缺失字段，不能丢失上一轮已识别出的 `location=南昌`、`budget_max=200`。

**追问上限**：连续追问不超过 2 轮；保留该限制作为产品级降级策略。
- 若缺失 `location`，无法生成候选，必须继续开放式澄清城市或区域。
- 若已有 `location`，但缺少 `check_in` 或 `check_out/nights`，超过追问上限后不再继续追问；系统临时默认 `Asia/Shanghai` 今天入住、明天离店、`nights=1`，进入完整推荐与价格流程，并在响应文案中明确说明“用户未提供日期，已按今天/明天查询，可修改日期重查”。
- 该默认日期只能用于当前查询，不得写入长期用户偏好；`ParsedIntent.date_source` 必须标记为 `system_default_after_clarify_limit`。
- 若已有 `location + check_in + check_out`，直接进入完整推荐流程。
- 追问上限只控制对话体验和降级路径，不允许跳过价格模块的完整日期校验。

##### 业务分发前置条件

**候选搜索**只要求 `location` 存在，但正常对话主流程仍应优先补齐日期后再进入完整推荐；除非后续显式配置"仅搜索候选"模式。

**价格模块**只允许在 `check_in` 与 `check_out` 均存在时执行。日期范围不完整时必须：
- 不调用 `FetchPlatformPrices`
- 不给酒店写入价格
- 不展示伪实时价格
- 将价格评分标记为无价格数据，或使用明确降级分

**价格详情接口日期语义**：`GET /api/hotels/{id}/prices` 必须按以下优先级确定价格日期：
1. 显式 query 参数 `check_in/check_out`
2. 当前 session `latest_intent.check_in/check_out`
3. 仍缺失时返回结构化 `price_status=requires_dates`，不查价、不写价

若日期来自追问上限默认值，接口可使用该日期查价，但必须返回 `date_source=system_default_after_clarify_limit`，方便前端提示。

**候选搜索阶段不得写入价格**：`SearchHotelsOnline` 只能提取 `name`、`address`、`city`、`brand`、`star`、`rating`、`image_urls`、`tags`，不得提取或赋值 `prices`。

**搜索失败不得伪造数据**：`POST /api/search`、`POST /api/search/clarify` 与 SSE 流在无候选或无推荐时必须返回空列表和可解释失败/重试文案，不得调用 demo 数据生成器，不得构造“模拟酒店”“模拟价格”“模拟评分”。

**前端展示防线**：没有真实过夜价格时不得展示 `min_price`。后端优先保证无完整日期不写入价格；前端可补充展示文案：`未提供入住/离店日期，暂不展示实时价格`。当 `date_source=system_default_after_clarify_limit` 时，搜索结果页、聊天结果和酒店详情价格区必须展示醒目标识：`你暂未提供入住日期，系统已按当前日期为你查询价格；当前使用 {check_in} 入住、{check_out} 离店，价格仅供该日期参考，可修改日期重新查询。`

##### 价格过滤规则

`fetch_platform_prices.py` 创建 `HotelPrice` 前必须过滤无效价格：

**排除词**（`room_type`/标题/摘要中出现即跳过）：
```text
钟点房、小时房、休息房、午休房、日租房、4小时、3小时、2小时、
代金券、优惠券、团购券、套餐券、餐饮券、温泉券
```

**无效价格**（跳过条件）：
- `price` 缺失、null、≤ 0
- 明显不是每晚过夜住宿价格
- 无法判断是否为过夜住宿

##### 评分归一化

`search_hotels_online.py` 提取的 `rating` 必须归一化为 0~5 分制：

| 原始分制 | 归一化规则 |
|---------|-----------|
| 0~5 | 保持不变 |
| 5~10 | 除以 2 |
| 10~100 | 除以 20 |
| 非法值 | 丢弃，设为 null |

##### 可观测性

需增加以下结构化日志事件（INFO 级）：

| 事件 | 触发时机 |
|------|---------|
| `intent.rule_hit` | 规则引擎成功解析 |
| `intent.llm_fallback` | 规则未命中，进入 LLM 兜底 |
| `intent.json_parse_failed` | LLM JSON 解析失败（WARNING 级） |
| `intent.merge` | 新旧 intent 合并完成 |
| `intent.missing_fields` | 触发追问 |
| `intent.dispatch_blocked` | JSON 失败导致分发阻断 |
| `price.skipped_missing_dates` | 因日期不完整跳过价格查询 |
| `price.filtered_non_overnight` | 过滤非过夜住宿价格 |

日志不得记录 API Key，不得记录 API Key 前缀、长度或掩码片段，也不得记录超长完整 Prompt。

##### 实施影响范围

| 文件 | 操作 | 说明 |
|------|------|------|
| `src/core/types.py` | 修改 | 扩展 `ParsedIntent`，新增完整性判断辅助属性 |
| `src/skills/date_resolver.py` | 新增 | 基于 `Asia/Shanghai` 当前日期解析相对日期 |
| `src/skills/intent_rules.py` | 新增 | 规则优先的意图和槽位抽取 |
| `src/skills/extract_hotel_info.py` | 修改 | 统一编排规则、LLM 兜底、校验、追问 |
| `config/prompts/intent_parsing.txt` | 修改 | 注入日期上下文和更严格 JSON 输出协议 |
| `src/agents/coordinator.py` | 修改 | 稳定合并历史 intent 和新解析结果 |
| `src/api/routes/search.py` | 修改 | `clarify` / `stream` 流程保留 `prev_intent` 与会话状态 |
| `src/agents/price_agent.py` | 修改 | 日期范围不完整时跳过价格查询 |
| `src/skills/fetch_platform_prices.py` | 修改 | 要求日期范围并过滤无效价格类型 |
| `src/skills/search_hotels_online.py` | 修改 | 候选搜索阶段不再抽取或写入 `prices` |

##### 测试落点

| 测试文件 | 覆盖重点 |
|---------|---------|
| `tests/unit/test_date_resolver.py` | `今天`、`明天`、`后天`、`下周五`、日期范围、`住N晚` 推导 |
| `tests/unit/test_intent_rules.py` | 城市/预算/日期/晚数/清空预算/移除早餐等规则解析 |
| `tests/unit/test_extract_hotel_info.py` | 规则命中不调 LLM、LLM JSON 校验、非法 JSON 降级 |
| `tests/integration/test_intent_clarify_v2.py` | 多轮追问、历史 intent 合并、换城市、清预算、追问上限默认日期 |

`test_intent_clarify_v2.py` 至少覆盖以下集成场景：

| 场景 | 期望行为 |
|------|---------|
| `南昌200元酒店` | 追问入住日期，不返回酒店卡片 |
| 上一步后输入 `今天` | 保留 `location=南昌`、`budget_max=200`，继续追问住几晚 |
| 再输入 `住一晚` | 补齐 `check_out`，进入搜索和推荐流程 |
| `南昌今天住一晚200以内` | 规则完整解析，直接进入搜索 |
| `南昌今天住一晚` 后输入 `换成杭州` | `location` 改为杭州，日期和晚数保留 |
| `南昌今天住一晚300以内` 后输入 `不限预算` | 清空预算字段，其他字段保留 |
| 已有 `location` 但连续 2 轮未补齐日期 | 默认 `Asia/Shanghai` 今天入住、明天离店，标记 `date_source=system_default_after_clarify_limit`，进入完整推荐并提示用户日期来源 |

##### 验收标准

V2 完成后必须满足：

1. `南昌200元酒店` → 追问入住日期，不返回酒店卡片
2. 上一步后回答 `今天` → 保留 `location=南昌` 和 `budget_max=200`，继续追问住几晚
3. 再回答 `住一晚` → 推导离店日期并进入搜索
4. `南昌今天住一晚200以内` → 规则完整解析，不调用 LLM
5. `南昌今天住一晚` 后输入 `换成杭州` → 只更新地点，日期和晚数保留
6. `南昌今天住一晚300以内` 后输入 `不限预算` → 清空预算，地点和日期保留
7. 已有地点但连续 2 轮未补齐日期 → 默认今天入住、明天离店并查价，响应必须说明日期为系统临时默认
8. 候选搜索阶段不写入 `prices`
9. 日期范围不完整时，Price Agent 不查价
10. 钟点房、小时房、券类价格不出现在 `Hotel.prices`
11. `rating=9.2` 归一化为 `4.6`
12. LLM 返回非法 JSON 时不进入搜索流程
13. 新增测试覆盖日期解析、规则抽取、多轮合并、追问上限默认日期和价格前置拦截

#### 5.3.6 Libs 层 (可插拔抽象)

| 抽象接口 | 当前默认实现 | 可替换选项 |
|---------|------------|----------|
| `BaseLLM` | Qwen3-Max (DashScope) | OpenAI / DeepSeek / Ollama |
| `BaseVisionLLM` | Qwen-VL-Max (DashScope) | GPT-4o Vision / LLaVA |
| `BaseSearch` | SerpAPI / Tavily | Google Custom Search / Bing / Baidu |

### 5.4 核心数据实体 (ER 骨架)

```
┌──────────┐     ┌──────────────┐     ┌───────────────┐
│   User   │────→│ SearchQuery  │────→│Recommendation │
│          │     │              │     │               │
│ id       │     │ id           │     │ id            │
│ name     │     │ user_id (FK) │     │ query_id (FK) │
│ email    │     │ raw_text     │     │ hotel_id (FK) │
│ created  │     │ parsed_intent│     │ final_score   │
└──────────┘     │ constraints  │     │ price_score   │
                 │ created_at   │     │ review_score  │
                 └──────────────┘     │ visual_score  │
                                      │ reason        │
┌──────────────┐                      │ rank          │
│UserPreference│                      │ matched_fact. │
│              │                      └───────────────┘
│ user_id      │                             │
│ budget_min   │                             ▼
│ budget_max   │                      ┌───────────┐
│ style_pref   │                      │   Hotel   │
│ brand_pref   │                      │           │
│ scenario     │                      │ id        │
│ location_pref│                      │ name      │
│ facility_pref│                      │ address   │
│ ota_pref     │                      │ city      │
│ negative_pref│                      │ brand     │
│ source       │                      │ star      │
└──────────────┘                      │ latitude  │
                                      │ longitude │
      ┌───────────────┐               └───────────┘
      │  HotelPrice   │──────────────────────▲
      │               │
      │ hotel_id (FK) │
      │ platform      │
      │ room_type     │
      │ price         │
      │ fetched_at    │
      └───────────────┘
```

`UserPreference` 采用匿名用户显式画像模型，不依赖 `User` 登录账号表：

| 字段 | 类型建议 | 说明 |
|------|---------|------|
| `id` | BIGINT / INT | 主键 |
| `user_id` | VARCHAR(80) | 匿名用户 ID，例如 `anon_xxx` |
| `budget_min` / `budget_max` | INT nullable | 预算范围 |
| `style_preference` | VARCHAR(64) nullable | 装修风格偏好 |
| `brand_preference` | JSON | 品牌偏好数组 |
| `scenario` | VARCHAR(64) nullable | 出行场景 |
| `location_preference` | JSON | 位置偏好数组 |
| `facility_preference` | JSON | 设施偏好数组 |
| `ota_preference` | JSON | OTA 平台偏好数组 |
| `negative_preference` | JSON | 负向偏好数组 |
| `source` | VARCHAR(32) | 默认 `explicit`，预留 `inferred` / `mixed` |
| `created_at` / `updated_at` | DATETIME | 创建与更新时间 |

约束：

```sql
UNIQUE KEY uniq_user_id (user_id)
```

如果后续同一用户需要同时保存 `explicit`、`inferred`、`mixed` 多种画像来源，可演进为 `UNIQUE KEY uniq_user_source (user_id, source)`。

### 5.5 关键接口骨架 (API Skeleton)

#### 搜索推荐域

- `POST   /api/search` — 提交酒店搜索需求（自然语言），请求体必须携带 `user_id=anon_{uuid}`；支持 `X-Session-Id` Header 实现多轮对话记忆；响应需包含 `profile_used`、`merged_intent`、`merge_sources`，推荐项需包含 `matched_factors`
- `GET    /api/recommendations/{id}` — 获取推荐结果 Top 10；必须携带同一 `X-Session-Id`，结果只在当前 session 的 `query:{query_id}` 下读取
- `POST   /api/search/clarify` — 澄清追问交互；必须携带同一 `X-Session-Id`，从当前 session 的 `query:{query_id}` 读取上一轮状态

#### 酒店详情域

- `GET    /api/hotels/{id}` — 酒店详情（聚合多平台数据），返回当前 session 的 `check_in/check_out/date_source` 供价格区提示
- `GET    /api/hotels/{id}/prices` — 同一酒店跨平台比价；支持 `check_in/check_out` query 参数，缺失时复用当前 session 最近意图日期，仍缺失则返回 `price_status=requires_dates`
- `POST   /api/hotels/compare` — 多家酒店横向对比

#### 用户偏好域

- `GET    /api/users/{user_id}/preferences` — 查询匿名用户显式偏好；存在时返回 `preferences`，不存在时返回 `preferences: null`
- `PUT    /api/users/{user_id}/preferences` — upsert 匿名用户显式偏好；成功返回 `success` 和 `updated_at`，失败不得显示保存成功
- `DELETE /api/users/{user_id}/preferences` — 清空匿名用户显式偏好；物理删除，不清除前端 `anonymous_user_id`
- `GET    /api/users/{user_id}/history` — 查询搜索/推荐历史

偏好字段校验：

```text
user_id 必须以 anon_ 开头，总长度不超过 80
budget_min >= 0
budget_max >= 0
budget_min <= budget_max
style_preference / scenario 最大长度 64
brand_preference 最多 20 个
facility_preference / location_preference / negative_preference 最多 50 个
ota_preference 最多 20 个
单个偏好字符串最大长度 64
```

### 5.6 数据流说明

#### 5.6.1 实时查询流（主路径）

```
用户: "上海外滩附近500以内，现代简约风，明天住一晚，要有早餐"
前端: 读取 localStorage 中的 anonymous_user_id，并随 query 提交 user_id
     │
     ▼
┌─────────────────┐
│  MemoryManager  │  Phase F: 从 SessionStore 读取对话历史
│  记忆加载        │  → history = store.get(session_id, "history")
└────────┬────────┘  → 首次为空，追问时携带前 N 轮上下文
         │
         ▼
┌─────────────────┐
│  Coordinator    │  读取 history + 注入当前日期/时区
│  意图解析        │  规则优先解析；未命中再由 Qwen3-Max 兜底
│                 │  → {地点:上海外滩, 入住:明天, 晚数:1, 预算:≤500}
└────────┬────────┘
         │ 核心字段完整? (location + check_in + check_out/nights)
         ├─ 否 → 针对缺失字段追问 → 用户补充 → 合并历史 intent 后重新判断
         │
         │ 是
         ▼
┌─────────────────┐
│ PreferenceService│ 根据 user_id 读取 user_preferences
│ 显式偏好读取     │ 读取失败时记录 warning，profile_error=true
└────────┬────────┘  → 不中断搜索，降级为 current_intent + default_values
         ▼
┌─────────────────┐
│ ProfileMergeSvc │ current_query > user_profile > default
│ 意图与画像合并   │ → merged_intent + merge_sources + profile_used
└────────┬────────┘
         ▼
┌─────────────────┐
│  Coordinator    │  SerpAPI 搜索 "上海外滩附近酒店"
│  搜索候选        │  → Qwen3-Max 提取 30 家候选酒店结构化信息
│                 │  → 仅提取名称/地址/评分/图片/标签，不写入价格
└────────┬────────┘
         │ 并行分发
         ├──────────────────┬──────────────────┐
         ▼                  ▼                   ▼
┌──────────────┐  ┌──────────────┐  ┌──────────────────┐
│ Price Agent  │  │ Review Agent │  │  Visual Agent     │
│              │  │              │  │                   │
│ 完整日期校验 │  │ ChromaDB 检索│  │ SerpAPI 获取图片  │
│ SerpAPI 获取 │  │ 酒店评价     │  │ Qwen-VL-Max 分析  │
│ 过夜住宿价格 │  │ Qwen 总结    │  │ 装修风格匹配      │
│ 过滤钟点/券类│  │              │  │                   │
│              │  │              │  │                   │
│→ price_score │  │→ review_score│  │→ visual_score     │
└──────┬───────┘  └──────┬───────┘  └────────┬─────────┘
       │                 │                    │
       └─────────────────┼────────────────────┘
                         ▼
              ┌─────────────────────┐
              │  Coordinator 汇总    │
              │                      │
              │  final = 0.4×price   │
              │       + 0.3×review   │
              │       + 0.3×visual   │
              │                      │
              │  排序 → Top 10       │
              │  + 每家推荐理由       │
              │  + matched_factors    │
              │  + 价格明细           │
              │  + 评价摘要           │
              │  + 风格分析           │
              └─────────────────────┘
                         │
                         ▼
              ┌─────────────────────┐
              │  MemoryManager      │  Phase F: 压缩结果为摘要
              │  记忆写回            │  → 追加 user + assistant 到 history
              │                     │  → store.set(session_id, "history", history)
              └─────────────────────┘
                         │
                         ▼
                   返回给用户
              (响应 Header 携带 X-Session-Id)
```

推荐解释要求：

```json
{
  "matched_factors": {
    "current_query": ["city", "budget_max", "style_preference"],
    "user_profile": ["brand_preference", "facility_preference"],
    "default": []
  }
}
```

- `current_query` 字段用于说明“符合你本次搜索的条件”。
- `user_profile` 字段用于说明“同时匹配你保存的偏好”。
- `default` 字段一般不强调为用户偏好。
- 推荐理由不得混淆本次搜索与历史画像。例如用户本次搜索“日式温馨”，历史画像为“现代简约”，不得写成“符合你保存的日式温馨偏好”。

#### 5.6.2 离线数据摄取流（RAG Ingestion）

**原始摄取流（Phase A~G，保留不变）**：

```
酒店评价 / 旅游攻略文档
     │
     ▼
┌─────────────────┐
│    Loader       │  读取 TXT/MD/PDF 文件
└────────┬────────┘
         ▼
┌─────────────────┐
│    Chunker      │  RecursiveCharacterTextSplitter
└────────┬────────┘
         ▼
┌─────────────────┐
│   Embedder      │  Qwen text-embedding-v3 (DashScope)
└────────┬────────┘
         ▼
┌─────────────────┐
│   ChromaDB      │  存入 hotel_reviews / travel_guides 集合
└─────────────────┘
```

**证据管道摄取流（Phase H 新增 — 逐酒店即时入库 + 断点续传）**：

```
城市/商圈/酒店种子清单 (seed_hotels/*.json)
     │
     ▼
┌──────────────────────┐
│  query_templates.py  │  10 类查询模板 × 三级分层生成
└──────────┬───────────┘
           │
           ▼ 加载 checkpoint（已完成酒店 UID 集合）
           │
     ╔═══════════════════════════════════════════════════╗
     ║  逐家酒店循环（跳过已完成 → 失败容错 → 断点保存）   ║
     ║                                                   ║
     ║  ┌──────────────────────┐                         ║
     ║  │  batch_collector.py  │  Search API（频控+重试） ║
     ║  └──────────┬───────────┘                         ║
     ║             ▼                                     ║
     ║  ┌──────────────────────┐                         ║
     ║  │  llm_extractor.py    │  Qwen3-Max 结构化提取║
     ║  └──────────┬───────────┘                         ║
     ║             ▼                                     ║
     ║  ┌──────────────────────┐                         ║
     ║  │  text_cleaner.py     │  清洗 + 广告过滤        ║
     ║  │  dedup.py            │  三级去重               ║
     ║  │  sampler.py          │  分层采样               ║
     ║  │  confidence.py       │  置信度打分             ║
     ║  │  risk_flags.py       │  风险标签检测           ║
     ║  │  expiration.py       │  过期管理               ║
     ║  └──────────┬───────────┘                         ║
     ║             ▼                                     ║
     ║  ┌──────────────────────┐                         ║
     ║  │ evidence_ingestion   │  即时入库 ChromaDB      ║
     ║  │ audit_log            │  即时写入审计日志       ║
     ║  └──────────┬───────────┘                         ║
     ║             ▼                                     ║
     ║       保存 checkpoint.json                        ║
     ╚═══════════════════════════════════════════════════╝
           │
           ▼ 所有酒店处理完毕
     ┌──────────────┐
     │  汇总报告     │  processed / skipped / failed 统计
     └──────────────┘
```

**断点续传机制**：
- 断点文件：`data/evidence/audit_logs/checkpoint.json`，记录已完成酒店 UID 集合
- 每家酒店处理成功后立即保存断点，中断重启时自动跳过已完成酒店
- 单酒店采集/提炼失败时记录错误并跳过，不中断整体管道
- 命令行参数 `--no-resume` 可强制全量重跑（忽略断点）

### 5.7 配置驱动设计

```yaml
# config/settings.yaml

# LLM 配置 (统一通义千问)
llm:
  provider: dashscope
  text_model: qwen3-max              # 意图解析、推荐报告
  fast_model: qwen3-max             # 数据提取、评价总结
  vision_model: qwen-vl-max         # 图片分析
  embedding_model: text-embedding-v3
  api_key: "${DASHSCOPE_API_KEY}"

# Agent 配置
agents:
  score_weights:                     # 综合评分权重
    price: 0.4
    review: 0.3
    visual: 0.3
  max_candidates: 30                 # 候选酒店数量
  top_k: 10                          # 最终推荐数量

# 搜索引擎配置
search:
  provider: serpapi
  api_key: "${SERPAPI_KEY}"

# 意图识别配置 (V2)
intent_recognition:
  timezone: Asia/Shanghai
  rule_first: true                    # 简单高置信输入先走规则
  require_stay_dates_for_price: true  # 无完整入住/离店日期不查价
  exclude_hourly_room: true           # 默认排除钟点房/小时房/休息房/日租房
  default_guests: 2
  default_room_count: 1

# RAG 配置
rag:
  vector_store: chroma
  persist_path: ./data/chroma
  chunk_size: 500
  chunk_overlap: 50

# 数据库配置
database:
  host: localhost
  port: 3306
  name: hotel_advisor
  user: "${DB_USER}"
  password: "${DB_PASSWORD}"

# MCP 配置
mcp:
  transport: stdio
  server_name: hotel-advisor

# 会话记忆配置 (Phase F 新增)
memory:
  max_turns: 3                           # 滑动窗口：保留最近 3 轮对话
  session_ttl: 1800                      # 会话过期时间（秒），默认 30 分钟
  store_backend: memory                  # memory | redis（Phase 2）
  summary_max_hotels: 5                  # assistant 摘要中最多展示的酒店数

# 离线证据管道配置 (Phase H 新增)
evidence_pipeline:
  enabled: true
  seed_hotels_path: ./data/evidence/seed_hotels/
  audit_log_path: ./data/evidence/audit_logs/

  # 采集配置
  collector:
    provider_concurrency: 3              # 搜索 provider 并发数
    city_concurrency: 2                  # 城市级并发数
    max_retry: 3                         # 最大重试次数
    base_backoff_ms: 800                 # 退避基础延迟
    jitter: 0.2                          # 退避抖动系数
    candidates_per_hotel: 30             # 每酒店候选片段数

  # LLM 提炼配置
  extractor:
    model: qwen3-max
    prompt_template: evidence_extract.txt
    max_retry: 2                         # 解析失败重试次数
    evidence_text_min: 25                # 证据文本最少汉字数
    evidence_text_max: 90                # 证据文本最多汉字数

  # 清洗配置
  cleaner:
    min_chinese_chars: 12                # 短评过滤阈值
    ad_keywords: ["加微信", "优惠券", "代理", "引流"]

  # 入库配置
  ingestion:
    chunk_size: 380                      # 仅长文档使用
    chunk_overlap: 60
    skip_chunk_below: 90                 # 短于此字符数的证据卡不切分
    collection_reviews: hotel_review_evidence
    collection_guides: travel_guide_evidence
    collection_audit: audit_shadow_corpus

  # 过期配置
  expiration:
    search_api_soft_days: 30
    search_api_hard_days: 90
    manual_soft_days: 60
    manual_hard_days: 180
    guide_soft_days: 180
    guide_hard_days: 365
```

### 5.8 扩展性设计要点

1. **新增 LLM Provider**：实现 `BaseLLM` 接口，在配置文件指定 `provider` 即可切换
2. **新增搜索引擎**：实现 `BaseSearch` 接口，注册到 Skill 中
3. **新增 Agent**：在 `graph.py` 中添加新节点和边，Coordinator 自动编排
4. **调整评分权重**：修改 `settings.yaml` 中 `agents.score_weights` 即可，零代码

---

## 6. 项目排期

### Phase A：工程基座与核心类型（第 1~2 周）

**目标**：搭建项目骨架，定义核心数据类型与配置体系，确保后续模块有统一的基础可依赖。

| # | 任务 | 关键文件 | 验收标准 |
|---|------|---------|---------|
| A1 | 工程初始化：目录结构、`pyproject.toml`、`requirements.txt`、`.env.example` | 项目根目录 | `pip install -e .` 可成功安装 |
| A2 | 核心数据类型定义：`Hotel`、`Score`、`Recommendation`、`SearchQuery` | `src/core/types.py` | 类型有完整的字段注释和示例 |
| A3 | 配置加载体系：`settings.yaml` + `Settings` Pydantic 模型 | `src/core/settings.py`, `config/settings.yaml` | 环境变量覆盖、缺省值、校验均可用 |
| A4 | MySQL 数据库连接 + ORM 模型 | `src/libs/db/mysql_client.py`, `models.py` | Docker 启动 MySQL 后可自动建表 |
| A5 | LLM 抽象层：`BaseLLM` + `QwenLLM` 实现 | `src/libs/llm/base_llm.py`, `qwen_llm.py` | Mock API 单元测试通过 |
| A6 | 搜索引擎抽象层：`BaseSearch` + `SerpAPISearch` 实现 | `src/libs/search/base_search.py`, `serpapi_search.py` | Mock API 单元测试通过 |
| A7 | Docker Compose 编排（MySQL + 后端） | `docker-compose.yml` | `docker compose up` 一键启动 |

### Phase B：Coordinator Agent + 候选搜索 MVP（第 3~4 周）

**目标**：实现从用户输入到候选酒店列表的完整链路（意图解析 → 搜索 → 结构化提取），暂不含子 Agent 评分。

| # | 任务 | 关键文件 | 验收标准 |
|---|------|---------|---------|
| B1 | 意图解析 Skill V2：规则优先 + 日期归一化 + LLM 兜底 | `src/skills/extract_hotel_info.py`, `src/skills/date_resolver.py`, `src/skills/intent_rules.py`, `config/prompts/intent_parsing.txt` | `intent_parsing.txt` 包含日期上下文、JSON Schema、合法枚举、禁止凭空补槽、多轮补充示例；`南昌200元酒店` 追问入住日期；`今天` 合并历史 intent；`住一晚` 推导离店日期 |
| B2 | 酒店搜索 Skill：SerpAPI 调用 + 候选结果解析 | `src/skills/search_hotels_online.py` | 返回 ≥ 10 条候选，字段完整；候选阶段不写入 `prices` |
| B3 | Coordinator Agent 基本逻辑 | `src/agents/coordinator.py`, `state.py` | 意图解析 → 搜索 → 返回候选列表 |
| B4 | FastAPI 搜索接口 | `src/api/routes/search.py`, `schemas/search_schema.py` | `POST /api/search` 返回候选 JSON |
| B5 | 追问交互逻辑 | `src/api/routes/search.py` | 缺 location / check_in / check_out 或 nights 时按字段精准追问，追问补充后不丢历史字段；连续追问超过 2 轮时按已有字段降级执行 |
| B6 | 单元测试 + 集成测试 | `tests/unit/`, `tests/integration/` | 覆盖意图解析、搜索、Coordinator，以及 `南昌200元酒店→今天→住一晚`、换城市、清预算、追问上限默认日期等场景 |

### Phase C：三路 Agent 并行评分（第 5~7 周）

**目标**：实现 Price / Review / Visual 三个子 Agent，Coordinator 编排并行执行，综合评分输出 Top 10。

| # | 任务 | 关键文件 | 验收标准 |
|---|------|---------|---------|
| C1 | Price Agent + 比价 Skills | `src/agents/price_agent.py`, `src/skills/fetch_platform_prices.py`, `calculate_price_score.py` | 完整入住/离店日期下返回各平台过夜住宿价格 + `price_score`；日期不完整时不查价；过滤钟点房/券类价格 |
| C2 | RAG 模块：文档摄取 Pipeline | `src/rag/ingestion.py`, `chunker.py`, `embedder.py` | 测试文档摄取后可被检索命中 |
| C3 | Review Agent + 评价 Skills | `src/agents/review_agent.py`, `src/skills/rag_search_reviews.py`, `summarize_reviews.py` | 返回评价摘要 + `review_score` |
| C4 | Vision LLM 封装 | `src/libs/llm/qwen_vision.py` | Mock 测试通过，图片描述格式正确 |
| C5 | Visual Agent + 风格分析 Skills | `src/agents/visual_agent.py`, `src/skills/fetch_room_images.py`, `analyze_room_style.py` | 返回风格标签 + `visual_score` |
| C6 | LangGraph 并行编排 | `src/agents/graph.py` | 三路 Agent 并行执行，Coordinator 汇总排序 |
| C7 | 综合评分 + Top 10 输出 | `src/core/scoring.py` | 加权评分、排序、推荐理由完整 |
| C8 | Prompt 模板调优 | `config/prompts/*.txt` | 各 Skill 的 LLM 输出格式稳定可解析 |
| C9 | 集成测试 + E2E 场景 1 | `tests/` | 标准推荐流程端到端通过 |

### Phase D：MCP Server + 横向对比（第 8~9 周）

**目标**：通过 MCP 协议暴露酒店推荐能力，实现横向对比功能。

| # | 任务 | 关键文件 | 验收标准 |
|---|------|---------|---------|
| D1 | MCP Server 入口 + Stdio Transport | `src/mcp_server/server.py` | MCP Client 可连接并发现 Tools |
| D2 | `search_hotels` MCP Tool | `src/mcp_server/tools/search_hotels.py` | Copilot / Claude 可调用并获取推荐 |
| D3 | `compare_hotels` MCP Tool | `src/mcp_server/tools/compare_hotels.py` | 多酒店横向对比返回结构化结果 |
| D4 | `get_hotel_detail` MCP Tool | `src/mcp_server/tools/get_hotel_detail.py` | 单酒店详情 + 跨平台比价 |
| D5 | 酒店详情 REST API | `src/api/routes/hotels.py` | `GET /api/hotels/{id}` 返回完整信息 |
| D6 | E2E 场景 5：MCP 端到端测试 | `tests/e2e/` | Stdio JSON-RPC 调用返回合规响应 |

### Phase E：前端界面 + 用户体验（第 10~12 周）

**目标**：实现 React Web 前端，完成用户偏好管理与场景化推荐。

| # | 任务 | 关键文件 | 验收标准 |
|---|------|---------|---------|
| E1 | React 项目初始化（Vite + TailwindCSS + Shadcn/ui） | `frontend/` | `npm run dev` 可启动 |
| E2 | 搜索页面：自然语言输入 + 推荐结果卡片列表 | `frontend/src/pages/Search.tsx` | 展示 Top 10 卡片，含评分、价格、图片；搜索请求携带 `anonymous_user_id` |
| E3 | 酒店详情页：跨平台比价 + 评价摘要 + 风格分析 | `frontend/src/pages/HotelDetail.tsx` | 完整展示三维评分与推荐理由 |
| E4 | 横向对比页面 | `frontend/src/pages/Compare.tsx` | 2~5 家酒店并列对比，差异高亮 |
| E5 | 匿名用户 ID + 偏好 API + 前端 | `src/api/routes/users.py`, `frontend/src/lib/session.ts`, `frontend/src/pages/Preferences.tsx` | 生成 `anon_{uuid}`；偏好保存/加载/清空；保存失败明确提示；展示上次保存时间 |
| E6 | 显式画像合并与推荐解释 | `src/core/preference_service.py`, `src/core/profile_merge_service.py`, `src/agents/coordinator.py` | `current_query > user_profile > default`；返回 `merged_intent`、`merge_sources`、`profile_used`、`matched_factors` |
| E7 | 场景化推荐策略 | `src/agents/coordinator.py` | 不同场景动态调整权重 |
| E8 | Golden Test Set + 回归测试 CI | `tests/golden/` | PR 合并前自动运行，低于基线阻断；覆盖偏好读取、覆盖旧偏好、清空偏好、推荐解释不混淆 |

**Phase E 设计约束**：
- 本期只做显式画像，不做登录系统、跨设备识别、用户管理后台、隐式画像、向量画像、用户分群或 AB 实验。
- `anonymous_user_id` 不作为安全身份凭证，不用于敏感操作授权。
- 偏好保存以 MySQL 成功写入为准；MySQL 不可用时保存失败，前端必须提示“保存失败，请稍后重试”。
- 读取偏好失败不阻断搜索：记录 warning，使用 `current_intent + default_values` 继续，响应 `profile_used=false`、`profile_error=true`。

### Phase F：会话记忆 — 多轮对话上下文（第 13~14 周）

**目标**：从"单轮请求-响应"升级为"多轮有记忆的对话"，用户追问"第二家呢""换便宜的"无需重复描述条件。

> 详细功能规格见 [Feature Spec: Conversation Memory](../skills/draftspec.md)

| # | 任务 | 关键文件 | 验收标准 |
|---|------|---------|---------|
| F1 | 会话记忆数据模型 + 管理器 | `src/core/memory.py` | Message / ConversationHistory / MemoryManager 类可用，单元测试通过 |
| F2 | MemoryManager 单元测试 | `tests/unit/test_memory.py` | 9 个用例全绿：创建/追加/截断/摘要/序列化往返 |
| F3 | AgentState 新增 conversation_history 字段 | `src/agents/state.py` | 不破坏现有 graph 运行 |
| F4 | SearchRequest 新增 session_id 字段 | `src/api/schemas/search_schema.py` | 向后兼容（字段可选） |
| F5 | 搜索接口接入记忆读写 | `src/api/routes/search.py` | 首次搜索 → 创建 history → 写入 SessionStore |
| F6 | 意图解析节点接入 history 上下文 | `src/agents/coordinator.py` | 带 history 时 LLM 能正确解析"第二家""换便宜的"等指代 |
| F7 | 记忆 + 搜索集成测试 | `tests/integration/test_memory_search.py` | 5 个用例全绿：首次创建/追问续接/过期降级/跨 session 隔离/并发安全 |
| F8 | 全量回归测试 | 所有 tests/ | 现有 golden(10) + unit + integration 全绿，新增 14 个用例全绿 |
| F9 | DEV_SPEC 文档更新 | `DEV_SPEC.md` | 目录/模块/API/数据流/配置/排期均同步更新 |

**设计约束**（最小改动原则）：
- `graph.py` 图结构**不改动** — conversation_history 通过 AgentState 自然流入各节点
- `session.py` 已强化 `SessionStore` 抽象与 `InMemorySessionStore` 生命周期控制 — 支持 TTL、容量上限、`clear_session`、`delete_prefix`
- 三个子 Agent（price/review/visual）**不改动** — 不读 history，不受影响
- 前端**不改动** — session_id 通过 HTTP Header 自动传递，前端已存 localStorage
- **不引入新 pip 依赖**

### Phase G：Review RAG 混合检索优化（第 15~16 周）

**目标**：将 Review Agent 的单路稠密向量检索升级为「稠密 + BM25 稀疏 + RRF 融合 + Reranker 精排」混合检索，显著提升评价检索的召回质量。

> 详细功能规格见 [Review RAG 混合检索优化 Spec](../skills/review_rag_hybrid_search_spec.md)

| # | 任务 | 关键文件 | 验收标准 |
|---|------|---------|----------|
| G1 | BM25 稀疏检索模块 | `src/rag/bm25.py` | 中文分词 + BM25 索引构建/查询，单元测试通过 |
| G2 | RRF 融合模块 | `src/rag/fusion.py` | 双路排名融合（k=60），单元测试通过 |
| G3 | Reranker 精排模块 | `src/rag/reranker.py` | DashScope gte-rerank API 调用 + 降级策略，单元测试通过 |
| G4 | ChromaRetriever.hybrid_query() | `src/rag/retriever.py` | 稠密+稀疏+RRF 集合内混合召回，dense 与 BM25 均支持 `where` metadata filter，保留原 query() 不变 |
| G5 | RAGSearchReviews 集成混合检索 | `src/skills/rag_search_reviews.py` | 两集合分别 hybrid_query → 合并 → 权限防御过滤 → 统一 rerank → Top 5 |
| G6 | 混合检索配置化 | `config/settings.yaml` | rag_hybrid + reranker 配置项可用 |
| G7 | RAG metadata 权限过滤 | `src/rag/permissions.py`, `src/rag/bm25.py`, `src/rag/retriever.py` | 普通用户不可召回 admin-only；BM25 降级路径不可绕过权限；缺权限字段默认拒绝 |
| G8 | 单元测试 | `tests/unit/test_bm25.py`, `test_fusion.py`, `test_reranker.py`, `test_retriever_hybrid.py`, `test_rag_permissions.py` | 关键词命中、RRF 融合正确、降级可用、权限过滤正确 |
| G9 | 集成测试 | `tests/integration/test_hybrid_review_search.py` | 混合检索全链路通过，精确酒店名优先召回，Reranker 输入已授权 |
| G10 | 全量回归测试 | 所有 tests/ | 现有测试全绿，Review Agent 输出结构不变 |

**设计约束**（最小改动原则）：
- `review_agent_node()` 仅透传后端可信 `rag_role`（默认 `user`）— 检索质量提升对业务调用方透明
- `SummarizeReviews.execute()` **不改动** — 输入仍为最多 5 条评价
- `graph.py` **不改动**
- 原 `ChromaRetriever.query()` **保留** — `hybrid_query()` 并行共存
- Price Agent / Visual Agent / Coordinator **不改动**
- 前端**不改动**
- Reranker 失败 → 降级 RRF Top K；BM25 失败 → 降级纯稠密检索
- 任一降级路径都不得跳过 metadata 权限过滤；缺少权限字段的旧 chunk 需要 backfill 后才能被检索

### Phase H：评价证据管道 — 离线采集·清洗·入库（第 17~21 周）

**目标**：建立"可追溯、可清洗、可抽样、可审计"的评价证据离线管道，通过 Search API 批量采集公开评价信息，经 LLM 提炼、清洗去重、质量打分后入库 ChromaDB，为 Review Agent 在线检索提供高质量证据数据。

> 详细规格见 [评价证据管道 Spec](../skills/deep-research-report.md)

| # | 任务 | 关键文件 | 验收标准 |
|---|------|---------|----------|
| H1 | EvidenceCard 数据模型 + SourceTier/Sentiment/Dimension 枚举 | `src/pipeline/evidence_card.py`, `src/core/types.py` | Pydantic 模型含 25+ 字段，JSON 序列化往返正确 |
| H2 | 搜索查询模板引擎（10 类模板，三级分层生成） | `src/pipeline/query_templates.py` | 输入城市/商圈/酒店列表 → 输出搜索关键词列表 |
| H3 | 批量采集编排器（provider/city semaphore + backoff） | `src/pipeline/batch_collector.py` | 复用 TavilySearch/SerpAPISearch，频控 + 重试正常 |
| H4 | LLM 证据提炼器（Prompt + JSON 校验 + 重试） | `src/pipeline/llm_extractor.py`, `config/prompts/evidence_extract.txt` | 搜索结果 → EvidenceCard JSON，`parse_success_rate ≥ 95%` |
| H5 | 文本清洗管线（标准化 + 广告过滤 + 短评过滤） | `src/pipeline/text_cleaner.py` | 去 HTML、全半角统一、<12 汉字过滤、广告关键词过滤 |
| H6 | 三级去重引擎（raw_hash → canonical_hash → 语义近重复） | `src/pipeline/dedup.py` | 精确去重 + 规范化去重 + 相似度阈值去重 |
| H7 | 分层采样器（时间/情绪/维度/来源/密度/可信度） | `src/pipeline/sampler.py` | 六维配额控制，采样后各维度覆盖率达标 |
| H8 | 置信度打分器（证据级六因子 + 酒店级五因子） | `src/pipeline/confidence.py` | confidence 0~1 输出，review_confidence 聚合正确 |
| H9 | 风险标签检测器（9 种 risk_flag） | `src/pipeline/risk_flags.py` | 9 种触发条件均可正确检测并标记 |
| H10 | 证据入库管线（短卡不切 / 长文切分 → Embedding → ChromaDB） | `src/pipeline/evidence_ingestion.py` | 入库后 metadata 完整，`where` 过滤可用 |
| H11 | 审计日志 | `src/pipeline/audit_log.py` | 每条证据可回溯到 `source_url` |
| H12 | 软/硬过期管理 | `src/pipeline/expiration.py` | 按 `source_tier` 和 `collected_at` 正确标记过期 |
| H13 | 离线管线主入口 + 配置化 + 断点续传 | `src/pipeline/run_offline.py`, `config/settings.yaml` | 逐酒店即时入库，checkpoint 断点续传，`--no-resume` 全量重跑，单酒店失败不中断管道 |
| H14 | 在线检索适配（metadata 过滤 + 过期过滤 + review_confidence 输出） | `src/skills/rag_search_reviews.py`, `src/rag/retriever.py` | 优先查询证据集合，无结果降级原集合；review_confidence + risk_flags 随结果返回 |
| H15 | Reranker 模型升级 | `src/rag/reranker.py`, `config/settings.yaml` | `gte-rerank` → `qwen3-rerank`，配置可切换 |
| H16 | 单元测试 | `tests/unit/test_evidence_card.py`, `test_cleaner.py`, `test_dedup.py`, `test_sampler.py`, `test_confidence.py`, `test_risk_flags.py` | 各模块核心逻辑覆盖 |
| H17 | 集成测试（离线管线端到端） | `tests/integration/test_evidence_pipeline.py` | 模拟搜索结果 → 全链路 → ChromaDB 入库 → 可检索 |
| H18 | 样板城市数据集构建 | `data/evidence/seed_hotels/` | 1~2 城市，60~100 家酒店，1000~3000 条证据卡，`traceability_coverage = 100%` |
| H19 | 全量回归测试 | 所有 `tests/` | 现有测试全绿，Review Agent 输出结构兼容 |

**设计约束**（增量原则）：
- 现有 `hotel_reviews` / `travel_guides` 集合**保留不变**，Phase H 新增 `hotel_review_evidence` / `travel_guide_evidence` / `audit_shadow_corpus` 并存
- 在线检索**优先查询证据集合**，无结果时降级为原集合
- `review_agent_node()` **不改动**，review_confidence + risk_flags 通过 metadata 透传
- `SummarizeReviews` **不改动**，输入仍为 Top 5 证据文本
- `graph.py` / Price Agent / Visual Agent / Coordinator / 前端**不改动**
- 合规硬规则：禁止批量爬取 OTA 原文；禁止绕过反爬；所有证据必须保留 `source_url` + `source_decl`
- 搜索接口必须做成**可替换的 provider adapter**，不绑死单一搜索供应商

### Phase I：在线推理性能优化（第 22 周）

**目标**：将搜索请求端到端响应时间从 ~3min 降至 ~15s，解决 DashScope 同步阻塞与 Agent 内部串行两大瓶颈。

#### 问题分析

完整请求链路：`parse_intent` → `search_candidates` → `[price_agent | review_agent | visual_agent]` → `aggregate`

| 瓶颈 | 根因 | 影响 |
|------|------|------|
| DashScope SDK 同步阻塞 | `Generation.call()` / `MultiModalConversation.call()` 为同步方法，在 `async` 函数中直接调用阻塞事件循环 | 三路 Agent 设计上并行，实际退化为串行 |
| Agent 内部逐酒店串行 | `for hotel in candidates` 循环内依次调用搜索 + LLM | N 家酒店 × 单次耗时 = N 倍延迟 |

假设 10 家候选酒店，优化前总计 ~63 次外部 API 调用串行执行，耗时 ~180s。

#### 优化方案

**方案 B：DashScope `run_in_executor` 异步化**

| 改动文件 | 改动内容 |
|---------|---------|
| `src/libs/llm/qwen_llm.py` | 引入 `ThreadPoolExecutor(max_workers=10)`，将 `Generation.call()` / `TextEmbedding.call()` / `MultiModalConversation.call()` 全部通过 `await loop.run_in_executor()` 卸载到线程池 |

核心代码模式：
```python
from concurrent.futures import ThreadPoolExecutor

_executor = ThreadPoolExecutor(max_workers=10)

# 原：response = Generation.call(...)     ← 阻塞事件循环
# 新：
loop = asyncio.get_event_loop()
response = await loop.run_in_executor(
    _executor,
    lambda: Generation.call(model=model, messages=messages, ...),
)
```

**方案 A：Agent 内部并发化（`asyncio.gather` + `Semaphore`）**

| 改动文件 | 并发度 | 改动内容 |
|---------|--------|---------|
| `src/agents/review_agent.py` | `Semaphore(5)` | 逐酒店串行 → `asyncio.gather` 并发执行 RAG 检索 + LLM 总结 |
| `src/skills/fetch_platform_prices.py` | `Semaphore(5)` | 逐酒店串行 → `asyncio.gather` 并发获取多平台价格 |
| `src/skills/fetch_room_images.py` | `Semaphore(5)` | 逐酒店串行 → `asyncio.gather` 并发获取房间图片 |
| `src/agents/visual_agent.py` | `Semaphore(3)` | 逐酒店串行 → `asyncio.gather` 并发 Vision LLM 分析（Vision 模型较重，降低并发） |

核心代码模式：
```python
semaphore = asyncio.Semaphore(5)

async def _score_one(hotel):
    async with semaphore:
        reviews = await search_skill.execute(hotel_name=hotel.name, ...)
        result = await summary_skill.execute(hotel_name=hotel.name, ...)
        return hotel.id, result["review_score"]

results = await asyncio.gather(*[_score_one(h) for h in candidates], return_exceptions=True)
```

#### 优化效果

| 指标 | 优化前 | 优化后 | 提升 |
|------|--------|--------|------|
| 三路 Agent 并行性 | 串行（事件循环阻塞） | 真正并行 | 3× |
| 单路 Agent 内部 | N 家酒店串行 | N 家并发（受 Semaphore 限流） | ~5× |
| 端到端延迟（10 家候选） | ~180s | ~15s | **~12×** |

#### 任务卡

| # | 任务 | 关键文件 | 验收标准 |
|---|------|---------|---------|
| I1 | DashScope SDK 异步化（`run_in_executor`） | `src/libs/llm/qwen_llm.py` | chat / embed / analyze_image(s) 均不阻塞事件循环 |
| I2 | Review Agent 并发化 | `src/agents/review_agent.py` | 10 家酒店并发评分，异常单独降级 |
| I3 | Price Agent 并发化 | `src/skills/fetch_platform_prices.py` | 逐酒店 gather + Semaphore(5) |
| I4 | Visual Agent 并发化 | `src/agents/visual_agent.py`, `src/skills/fetch_room_images.py` | 图片获取 + 风格分析均并发 |
| I5 | 全量回归测试 | 所有 `tests/` | 现有测试全绿，输出结构不变 |

**设计约束**：
- `graph.py` **不改动** — 并行编排由 LangGraph 负责，内部并发由各 Agent 自行管理
- 三路 Agent 的**输入输出结构不变** — 对 `aggregate_node` 和前端透明
- Semaphore 限流防止 DashScope API QPM 限制触发 429
- 线程池 `max_workers=10` 匹配最大并发需求（三路 × Semaphore(5)，但 Vision 仅 3）
- 所有异常仍走**原有降级逻辑**（失败酒店给 50.0 默认分）

---

## 7. 可扩展性与未来展望

### 7.1 更多 OTA 平台接入 (Extended OTA Coverage)

当前通过搜索引擎 API 间接获取 OTA 数据，未来可探索与更多平台的深度集成：

- **扩展搜索引擎源**：除 SerpAPI 外，接入 Bing Search API、百度搜索 API，提高国内平台（美团、飞猪）的数据覆盖率。
- **结构化数据适配**：为不同 OTA 平台定制 LLM 提取 Prompt，提升过夜住宿价格、房型、早餐/取消政策等有效字段的提取准确率，并持续过滤钟点房、券包、代金券等非住宿价格。
- **实时性增强**：引入 WebSocket 推送或定时轮询机制，在用户浏览推荐结果期间持续刷新价格变动。

### 7.2 自然语言对话式搜索 (Conversational Search)

> **Phase F（会话记忆）已开始实现此方向的 Phase 1** — 基于滑动窗口的多轮对话上下文。

从"单轮查询"升级为"多轮对话"，让用户在对话中逐步细化需求：

- **上下文记忆** ✅ Phase F 实现中：Coordinator Agent 维护对话状态，支持"刚才那个太贵了，有便宜点的吗？"这类追问，无需用户重复描述约束。Phase 1 采用滑动窗口（最近 3 轮），Phase 2 可升级为 Summary + Buffer 混合策略。
- **主动推荐**（未来）：当用户犹豫不决时，Agent 可主动提供决策建议（如"这两家综合分接近，但 A 早餐更好，B 装修更新"）。
- **流式输出**（未来）：通过 SSE (Server-Sent Events) 实现推荐结果的逐步呈现，减少用户等待感知。
- **长期记忆**（Phase 3 Vector Memory）：基于 Mem0 / Zep 将用户跨会话的偏好沉淀为长期记忆，实现"记住用户上周说过喜欢亚朵"。

### 7.3 价格趋势预测与最佳预订时机 (Price Trend & Timing)

帮助用户判断"现在预订还是再等等"：

- **历史价格采集**：定时采集热门酒店的价格数据，存入 MySQL 时序表，积累趋势数据。
- **趋势分析**：基于历史价格曲线与节假日日历，预测未来 7~14 天的价格走势（涨/跌/平稳）。
- **预订时机建议**：在推荐报告中增加"价格趋势"标签，如"当前价格处于近 30 天低位，建议尽早预订"。

### 7.4 行程联动推荐 (Trip-aware Recommendation)

将酒店推荐从孤立选择升级为行程感知的智能规划：

- **景点关联**：结合用户提到的旅游景点，推荐地理位置最优的酒店（步行 / 地铁可达）。
- **多日行程编排**：当用户行程跨多个城市或区域时，为每一站分别推荐酒店，并考虑交通衔接。
- **餐饮 / 交通联动**：未来可扩展为"酒店 + 附近美食 + 交通方案"的综合推荐。

### 7.5 社交化推荐 (Social Recommendation)

引入社交元素增强推荐的可信度与趣味性：

- **"同款"推荐**：展示与当前用户偏好相似的其他用户最终选择了哪家酒店（协同过滤思路）。
- **评价精选**：从 RAG 知识库中筛选"高质量评价"（详细、有图、近期），在推荐卡片中突出展示。
- **分享功能**：用户可将推荐结果一键生成分享卡片（酒店名 + 评分 + 价格 + 风格照片），发送给同行伙伴。

### 7.6 地图可视化选房 (Map-based Selection)

从"列表模式"扩展为"地图模式"，直观感受酒店位置：

- **地图标注**：在地图上标注 Top 10 酒店位置，颜色区分评分等级（绿色 = 高分、黄色 = 中等、红色 = 低分）。
- **POI 叠加**：叠加景点、地铁站、商圈等 POI 图层，用户可直观判断"离景点多远、交通是否方便"。
- **区域筛选**：支持在地图上画圈选择区域，仅展示圈内酒店，适合对位置有强偏好的用户。
- **技术选型**：前端使用高德地图 JS API（国内场景）或 Mapbox（国际场景），酒店坐标来自搜索引擎结构化数据。
## 12. 可观测性与诊断面板 (Phase I 新增)

### 12.1 目标

Phase I 在不改变推荐算法、RAG 排序和用户偏好逻辑的前提下，新增轻量本地可观测能力，用于快速判断一次搜索或一次测试失败发生在哪个链路。

本阶段以 `skills/observability_diagnostics_spec.md` 为子规格文档，整体能力包括：

- API、Agent、RAG、LLM、reranker 和测试用例结构化事件。
- 搜索链路贯穿 `trace_id` 与 `query_id`。
- 本地 JSONL 事件存储与 pytest JSON 诊断报告。
- 诊断 API 与 Prometheus 文本指标。
- 前端右下角低调诊断按钮和弹窗可视化面板。

### 12.2 技术设计

新增 `src/core/observability.py`，负责 trace 上下文、事件脱敏、耗时 span、JSONL 写入、summary 聚合和 Prometheus 文本输出。

事件统一字段为：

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

敏感字段不落原文；用户输入、完整 prompt、完整模型输出和 API key 只允许保存长度、短哈希和结构化指标。

### 12.3 API 骨架

新增诊断接口：

- `GET /api/diagnostics/summary`
- `GET /api/diagnostics/latest`
- `GET /api/diagnostics/queries/{query_id}`
- `GET /api/diagnostics/events`
- `GET /api/diagnostics/tests/latest`
- `GET /metrics`

`SearchResponse` 与 SSE `start/result/error/clarify` 事件可选返回 `trace_id`，保持现有字段兼容。

### 12.4 前端入口

前端全局布局右下角新增一个低调 `Activity` 图标按钮。点击后打开 `DiagnosticsPanel` 弹窗，展示：

- 成功率与错误率环形图。
- P95 耗时与估算成本指标卡。
- API/Agent 链路时间线。
- RAG 命中与降级状态条。
- pytest 分组结果柱状图。
- 最近错误摘要。

该入口只作为开发和测试诊断辅助，不替代主搜索、对话、详情和偏好页面。

### 12.5 测试方案补充

pytest session 结束时生成 `reports/diagnostics/latest.json`，包含测试通过/失败/跳过数量、按 unit/integration/e2e/golden 分组结果、失败异常摘要和最近诊断事件。

新增验证点：

- `tests/unit/test_observability.py` 验证事件脱敏、summary 聚合和 Prometheus 文本。
- `tests/integration/test_diagnostics_api.py` 验证诊断 API、测试报告 API 和 `/metrics`。
- 前端构建验证诊断按钮和弹窗类型正确。

### 12.6 配置

新增配置段：

```yaml
observability:
  enabled: true
  event_store_path: ./data/diagnostics/events.jsonl
  test_report_path: ./reports/diagnostics
  retention_days: 7
  redact_user_input: true
  cost_estimation_enabled: true
```
