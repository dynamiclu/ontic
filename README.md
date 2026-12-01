# Ontic（知本）· 基于本体技术的企业知识库管理平台

> 自托管的、以本体为核心的企业知识库平台。把「实体 / 关系 / 规则 / 决策」显式建模，
> 带确定性推理、全程溯源与人工治理，让 LLM 检索与问答建在可解释的结构之上，而不是黑盒相似度上。

**后端 Python · 前端 Svelte(SvelteKit) · 多租户 · 本体驱动 · 确定性推理 · 全程溯源**

---

## 它是什么

Ontic 融合两个项目的优点，各自取最强的一块：

| 来源 | 借来的优点 |
| --- | --- |
| [semantica](https://github.com/semantica-agi/semantica) | W3C 标准本体（OWL/SHACL/SKOS）、确定性推理（Datalog/Rete/SPARQL）、PROV-O 全程溯源、双时态事实、冲突检测 + 实体消解、多后端图存储、标准互操作 |
| customer_rag（本项目前身 ontology_rag） | 多租户 SaaS 级后端、草稿-确认本体生命周期、两条写入路径（LLM 抽取+人工审核 / 确定性 ETL）共用一套 schema、混合检索问答、LangGraph 术语安全网、智能发现（证据分档）、可见性/治理层 |

核心结论：**知识图谱是「语义治理层」，不是「检索加速器」**。向量检索负责「找到相关的东西」，
本体 + 推理 + 溯源负责「说清它是什么、为什么、能不能信、谁在什么时候说过」。

---

## 核心能力

- **本体建模**：实体类型 / 关系类型 / 约束 / 词汇表，草稿-确认两阶段生命周期，带变更审计与影响分析。
- **确定性推理**：从已确认本体 + 业务规则编译出 Datalog 规则，前向链推理，每条推断都带可解释的推导路径。
- **两条写入路径**：LLM 抽取（进人工审核队列）+ 确定性 ETL（不进审核），共用同一套已确认本体，全部打溯源。
- **双时态事实**：每条实体属性 / 关系带 `(valid_time, tx_time)`，支持「截至某时刻，事实是什么」的审计查询。
- **全程溯源**：PROV-O 语义，每条事实 / 边都记得「谁、何时、从哪来、怎么来的」，可导出给监管。
- **智能发现**：从表格和文档自动发现本体候选，按证据强度分三档（互证/有据/推测），tier 由确定性代码算，不由 LLM 自报。
- **冲突检测 + 实体消解**：多源冲突被标记而不是静默覆盖，近似重复可合并。
- **混合检索问答**：向量 + BM25 + 改写 + RRF + Rerank，术语安全网强制注入图谱上下文。
- **可见性 / 治理**：ACL、受众、发布/撤回/取代、评审日期、时间窗、组织树。
- **标准互操作**：导出 RDF(Turtle/JSON-LD)、OWL(本体)、SHACL(约束)、PROV-O(溯源)。

---

## 架构一览

```
SvelteKit 前端（知识浏览器 / 本体工作台 / 数据接入 / 审核 / 问答 / 治理）
        │
FastAPI（多租户 · 认证授权 · RBAC · CSRF）
        │
Domain services（本体生命周期 · 实体/关系 · 双写入 · 推理 · 溯源 · 治理）
        │
Reasoning（确定性：Datalog/Rete + 解释路径 + SHACL 校验）
        │
Knowledge pipeline（摄取→解析→规范化→分块→抽取→冲突→消解→建图，全带溯源）
        │
Storage（PostgreSQL+pgvector · Neo4j/AGE · SQLite(dev) · Redis，多后端可插拔）
        │
Interop/Export（RDF/OWL/SHACL/PROV-O · CSV/Parquet · REST API）
```

完整设计见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)，路线图见 [docs/ROADMAP.md](docs/ROADMAP.md)，领域术语见 [CONTEXT.md](CONTEXT.md)。

---

## 快速开始

### 前置条件

- Python 3.11+
- Node.js 20+（SvelteKit 2 / Vite 6）
- Docker Desktop（可选：Neo4j / PostgreSQL / Redis；**本地零配置开发用 SQLite，不需要 Docker**）

### 后端

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
uvicorn ontic.main:app --reload --port 8000
```

健康检查：`curl http://localhost:8000/ontic/healthz`

### 前端

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173/ontic/，/ontic/api 由 Vite 代理到后端
```

### 依赖服务（可选）

```bash
docker compose up -d neo4j postgres redis   # 生产/完整模式；本地开发不需要
```

---

## 目录结构

```
Ontic/
├── backend/
│   ├── ontic/
│   │   ├── main.py            # FastAPI 入口
│   │   ├── config.py          # pydantic-settings 配置
│   │   ├── db.py              # SQLAlchemy 引擎/会话（SQLite 默认，PG 可选）
│   │   ├── api/               # 路由：health / tenants / ontology / entities / ...
│   │   ├── domain/            # 领域服务：本体生命周期 / 实体 / 双写入 / 治理
│   │   ├── graph/             # 图后端抽象：base / neo4j / age
│   │   ├── reasoning/         # 确定性推理引擎（Datalog/Rete）
│   │   └── provenance/        # PROV-O 溯源
│   └── tests/
├── frontend/
│   └── src/
│       ├── routes/            # SvelteKit 路由（/ 前台、/admin 管理后台）
│       └── lib/
├── docs/                      # ARCHITECTURE.md / ROADMAP.md
├── docker-compose.yml
└── .github/workflows/ci.yml
```

---

## 测试与检索质量回归

```bash
cd backend
source .venv/bin/activate

ruff check ontic tests       # 代码规范
pytest                          # 单元 / 接口测试

# 检索质量回归：先灌入确定性样例数据，再跑 ground-truth 问题集
python scripts/seed_bookstore.py
python scripts/run_eval.py
```

`eval/questions.json` 是一组 ground-truth 问题（含负例），`scripts/run_eval.py` 只评估
**检索这一层**（实体 / 谓词召回），不依赖 LLM——这是回答准确度的地基。改动实体匹配、检索
或接地逻辑后跑一遍，即可量化是否变好 / 变差。CI 会在每次 push / PR 时自动执行
lint → 测试 → 灌数据 → eval（见 `.github/workflows/ci.yml`）。

---

## 状态

**早期脚手架阶段。** 目录结构、领域接口与设计文档已就位，业务闭环（本体 CRUD、双写入、推理、溯源）按
`docs/ROADMAP.md` 分阶段落地。当前 `uvicorn` 可启动并响应 `/ontic/healthz`，其余端点标注为待实现。
