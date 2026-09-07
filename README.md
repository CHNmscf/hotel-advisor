# 智能酒店甄选系统

面向个人用户的南昌酒店推荐应用。系统把“酒店当前客观质量”“是否匹配本次需求”“推荐依据是否充分”拆开计算，给出可追溯 Top 10，并跳转到携程、美团、抖音等公开酒店详情页确认房态与价格。

当前发布边界：南昌 60 家发布目录；不聚合实时价格，不抓团购/直播/券，不下单支付，不提供社区。Phase K 可靠性链已实现并默认运行在 `shadow`，真实 Provider 合同和灰度门禁通过前不能切换 `enforce`。旧 Price Agent 仅作为关闭的实验代码保留。

## 业务链路

```text
离线：公开搜索 → EvidenceCard → 历史证据仓库 → 动态口碑快照
     公开图片 → 身份/哈希/场景治理 → Vision 单图分析 → 视觉快照

在线：输入安全 → Intent V3 增量意图 → 强约束编译 → 南昌目录实体对齐
     → Harness 受控读取离线快照 → 候选资格 Gate → 酒店质量 + 个人匹配 + 推荐置信度
     → 推荐解释 → OTA 外链 → 匿名轻量反馈/错误信息审核队列
```

关键规则：未知数据返回 `null + 低置信度`，不填伪造的 50 分；评价新旧按事件时间而不是采集时间；严重近期卫生/设施问题不能进入前三；反馈不会直接修改酒店客观质量。

## 技术栈

- Python 3.11+、FastAPI、LangGraph、Pydantic 2
- Qwen3-Max / Qwen-VL-Max、SerpAPI/Tavily
- ChromaDB、MySQL 8、JSONL 可重放快照
- React 18、TypeScript、Vite 8、TailwindCSS
- MCP SDK 1.x（项目已固定 `<2`）

## 本地开发

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
Copy-Item .env.example .env
docker compose up -d mysql
python main.py
```

前端：

```powershell
cd frontend
npm install
npm run dev
```

打开 `http://localhost:3000`；API 文档位于 `http://localhost:8000/docs`。

## 离线数据与快照

先配置 `.env` 中的 `DASHSCOPE_API_KEY`、`SERPAPI_KEY` 和数据库参数。

1. 采集评价证据并重建动态口碑：

```powershell
python scripts/run_evidence_pipeline.py
```

管道会保存证据历史并基于全量历史重新计算时间衰减、趋势和恢复限速。也可从已有 EvidenceCard JSONL 重建：

```powershell
python scripts/rebuild_reputation_snapshots.py --input data/reputation/evidence_history.jsonl
```

2. 发现公开图片并离线生成视觉快照：

```powershell
python scripts/discover_hotel_images.py --output data/visual/discovered_assets.jsonl
python scripts/rebuild_visual_assessments.py --input data/visual/discovered_assets.jsonl
```

3. 每日检查 OTA/内容平台落地链接：

```powershell
python scripts/check_outbound_links.py
```

以上脚本都只处理公开、可追溯来源；正式发布前仍需人工抽检酒店实体、证据和图片归属。

## 测试与构建

```powershell
python -m pytest -q
cd frontend
npm run build
npm audit --audit-level=low
```

当前自动化基线为 `460 passed, 1 skipped`。跳过项是缺少显式 opt-in/真实凭据时的 Live Provider 合同测试，Release Gate 会将其记为“未运行”，不会冒充通过。测试覆盖多轮意图、强约束三值事实、Prompt Injection/SSRF/跨会话、安全降级、预算/超时/重试/熔断、检查点、Exact Replay、口碑与视觉、推荐置信度、外链和反馈审核。

## Docker 上线包

```powershell
Copy-Item .env.example .env
docker compose up -d --build
```

正式环境需在 `.env` 设置 `APP_ENV=production` 和高强度 `DIAGNOSTICS_ADMIN_TOKEN`。Phase K 保持 `shadow`；只有真实合同、Shadow 与人工门禁完成并挂载已批准的 `reports/phase_k/latest.json` 后，才可改为 `enforce`。

- Web：`http://localhost:3000`
- API：`http://localhost:8000`
- 健康检查：`http://localhost:8000/health`

运行数据通过独立 Docker volumes 持久化；发布目录不会被空 volume 覆盖。离线脚本可通过 `docker compose run --rm backend python scripts/<script>.py ...` 执行。

## 主要目录

```text
src/reputation/   动态口碑、趋势、恢复和证据历史
src/visual/       图片治理、Vision 执行、多图聚合和声明一致性
src/decision/     质量/匹配/置信度、探索位、决策审计和反馈
src/outbound/     OTA 外链状态与健康检查
src/intent_v3/    增量意图、字段来源、操作与固定请求路由
src/constraints/  强约束编译、事实解析与候选资格 Gate
src/security/     可信上下文、Prompt/URL/输出安全与脱敏
src/harness/      预算、超时、重试、熔断、检查点、回放与发布门禁
src/phase_k/      Phase K 固定图节点和受控运行策略
src/agents/       在线只读快照的 LangGraph 编排
src/api/          搜索、酒店快照、外链和反馈 API
skills/           Phase J 专项 DEV_SPEC
```

完整设计、公式和验收规则见 [DEV_SPEC.md](DEV_SPEC.md)。
