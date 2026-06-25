#   🏨 智能酒店甄选系统 (Hotel Advisor)

> AI Agent 驱动的跨平台酒店智能推荐服务

## 功能简介

一句话描述需求，AI 帮你跑完所有 OTA 平台，综合比价、评价、装修风格，直接给出 Top 10 推荐。

- **跨平台聚合**：美团、携程、抖音团购等多平台实时数据
- **三维评分**：价格 × 口碑 × 视觉 — 三路 Agent 并行评估
- **场景适配**：商务 / 亲子 / 情侣 / 穷游 自动识别，动态调权
- **MCP 就绪**：Copilot / Claude 可直接调用酒店推荐能力

## 技术栈

| 层级 | 技术 |
|------|------|
| 后端 | Python 3.11+ / FastAPI |
| LLM | 通义千问 (DashScope) — Qwen3-Max / Qwen-VL-Max |
| Agent | LangChain + LangGraph |
| RAG | ChromaDB + text-embedding-v3 |
| 数据库 | MySQL 8.0 (结构化) + ChromaDB (向量) |
| 搜索 | SerpAPI |
| MCP | Python MCP SDK (Stdio Transport) |
| 前端 | React + TailwindCSS + Shadcn/ui |

## 快速开始

### 1. 环境准备

```bash
# 克隆项目
git clone https://github.com/CHNmscf/hotel-advisor.git
cd hotel-advisor

# 创建虚拟环境
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS/Linux
source .venv/bin/activate

# 安装依赖
pip install -e ".[dev]"
```

### 2. 配置环境变量

```bash
cp .env.example .env
# 编辑 .env，填入 API Key 和数据库密码
```

### 3. 启动 MySQL

```bash
docker compose up -d mysql
```

### 4. 启动后端

```bash
python main.py
# 或
uvicorn src.api.app:app --reload --port 8000
```

### 5. 启动前端

```bash
cd frontend
npm install
npm run dev
```

### 6. 访问 API 文档

打开 http://localhost:8000/docs 查看自动生成的 Swagger UI。

前端开发服务默认运行在 http://localhost:3000，并通过 Vite proxy 访问后端 `/api`。

## 项目结构

```
hotel-advisor/
├── config/              # 配置文件 + Prompt 模板
├── docs/                # 主规格文档与运行报告
│   └── reports/         # 诊断、检查等输出
├── frontend/            # React 前端
├── scripts/             # 项目辅助脚本
├── skills/              # 子规格文档
├── src/
│   ├── api/             # FastAPI 服务层
│   ├── mcp_server/      # MCP Server
│   ├── agents/          # Multi-Agent 编排
│   ├── skills/          # 可插拔技能模块
│   ├── rag/             # RAG 检索模块
│   ├── libs/            # 外部服务抽象层
│   └── core/            # 核心类型与配置
├── tests/               # 测试
├── data/                # 数据目录
├── tools/               # 本机维护脚本与归档
├── main.py              # 启动入口
└── docker-compose.yml   # Docker 编排
```

## 开发状态

详见 [DEV_SPEC.md](DEV_SPEC.md)
