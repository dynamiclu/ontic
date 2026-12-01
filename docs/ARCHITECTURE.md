# Ontic · 架构设计

> 融合 semantica（标准本体 + 确定性推理 + 溯源）与 customer_rag（多租户 SaaS + 草稿/确认本体 + 双写入路径）
> 的架构方案。本文是**设计定稿**，代码按它落地；领域术语见 [CONTEXT.md](../CONTEXT.md)。

---

## 1. 定位与目标

**自托管的、以本体为核心的企业知识库管理平台。** 一句话：把「实体 / 关系 / 规则 / 决策」显式建模，带确定性
推理、全程溯源与人工治理，让 LLM 检索与问答建在可解释的结构之上。

三个核心目标：

| 目标 | 手段 |
| --- | --- |
| 知识可治理 | 本体草稿/确认生命周期 + SHACL 式约束 + 可见性/治理层（受众、发布/撤回/取代、时间窗） |
| 知识可解释 | 确定性推理（Datalog/Rete + 推导路径）+ PROV-O 全程溯源 + 双时态事实 |
| 知识可被 LLM 可靠使用 | 混合检索 + 术语安全网 + 两条写入路径（LLM 抽取审核 / 确定性 ETL） |

---

## 2. 设计约束与前提

| 维度 | 决策 | 说明 |
| --- | --- | --- |
| 业务场景 | 企业知识库管理（产品/SaaS 客服、商品目录、合规审计等多域） | 专有名词密集，对准确性与可解释性要求高于开放域问答 |
| 本体路线 | **混合**：LPG 操作存储 + SHACL 式约束 + 草稿/确认生命周期 + 确定性推理 + PROV-O 溯源 | 取两家之长；RDF/OWL/SHACL/PROV-O 作为**互操作/导出层**，不作为操作存储 |
| 图存储 | Neo4j（默认）/ Apache AGE（可选），`GraphBackend` 抽象可插拔 | 复用 customer_rag 的 LPG 经验，保留 semantica 的多后端思想 |
| 治理/镜像库 | PostgreSQL（生产）/ SQLite（本地零配置开发） | 存本体 schema、terms 镜像、溯源、审核队列、租户注册表、治理元数据 |
| 向量库 | pgvector（生产，与 PG 同库降运维）/ Milvus（大规模可选） | 早期可不启用，纯本体管理也能跑 |
| 推理引擎 | Datalog（前向链 + Rete 优化）+ 解释路径生成器 | 确定性、可复现、可解释；LLM 不参与推理 |
| 双时态 | 每条事实带 `valid_time` + `tx_time` | 支持审计查询与时间窗口 |
| 溯源 | PROV-O 语义，`rdflib` 做 RDF/OWL/SHACL/PROV-O 导出 | 标准互操作，监管可接受 |
| 服务层 | FastAPI + SSE | 流式问答、长任务轮询（发现/ETL run） |
| 前端 | SvelteKit（Svelte 5 + Vite） | 知识浏览器、本体工作台、审核、治理、问答 |
| 多租户 | `tenant_id` 唯一隔离维度，租户注册表 + RBAC | 继承 customer_rag 的成熟设计 |
| 大模型 | 国产云 API OpenAI 兼容端点，统一 provider 抽象 | LLM 仅用于抽取/改写/归纳，可插拔、可关闭 |

---

## 3. 整体架构图

```mermaid
flowchart TB
    subgraph FE["前端 SvelteKit"]
        Explorer["知识浏览器"]
        Workbench["本体工作台"]
        IngestUI["数据接入"]
        Review["审核 / 治理"]
        QA["问答"]
    end

    subgraph API["服务层 FastAPI"]
        Auth["认证授权 · RBAC · CSRF"]
        Tenant["多租户门禁"]
    end

    subgraph Domain["领域服务"]
        Ontology["本体生命周期<br/>draft/confirm"]
        Entities["实体 / 关系<br/>node_key + 双时态"]
        Writes["两条写入路径<br/>抽取审核 / ETL"]
        Reasoning["确定性推理"]
        Provenance["PROV-O 溯源"]
        Governance["可见性 / 治理"]
        Discovery["智能发现"]
    end

    subgraph Pipeline["知识管线"]
        P1["摄取→解析→规范化→分块"]
        P2["抽取→冲突检测→消解→建图"]
    end

    subgraph Storage["存储"]
        PG[("PostgreSQL<br/>治理/镜像 + pgvector")]
        Graph[("Neo4j / AGE<br/>知识图谱")]
        SQL[("SQLite<br/>本地开发")]
        Redis[("Redis<br/>会话/队列(可选)")]
    end

    subgraph Export["标准互操作"]
        RDF["RDF/OWL/SHACL/PROV-O 导出"]
    end

    FE --> API --> Domain
    Domain --> Reasoning
    Domain --> Provenance
    Domain --> Storage
    Pipeline --> Domain
    Domain --> Export
```

---

## 4. 核心概念模型

### 4.1 本体（四类对象，全部草稿/确认两阶段）

```
ontology_term_types      实体类型（extra_fields + node_key_template）
tenant_relation_types    关系类型（命名 ^[A-Z][A-Z0-9_]{0,63}$）
term_type_relation_allowlist   约束（SHACL 式允许组合）
vocabulary               SKOS 式词汇表（altLabel / broader / 定义）
```

### 4.2 实体（Term）与双时态事实

```
terms / 图节点: { tenant_id, node_key, standard_name, term_type, source }
属性/关系:      { subject, relation, object, extra, valid_from, valid_to, recorded_at, provenance }
```

- `node_key` 是身份（SQLite 主键 + 图 `MERGE` 键），`standard_name` 只是展示名——继承 ADR-0003。
- 每条属性/关系都是**双时态事实**：`valid_time` 说「现实里何时为真」，`tx_time` 说「系统何时记录」。

### 4.3 约束（SHACL 式，LPG 化）

约束模型借鉴 SHACL 的「形状 + 目标 + 违反报告」，但作用在 LPG 上：

- **组合约束**：`(subject_type, relation_type, object_type)` 才合法——继承 customer_rag 的 allowlist。
- **字段约束**：`value_type`（`string/number/integer/number[]`）、必填、取值域——继承 customer_rag 的 `extra_fields`。
- **基数/扇出约束**：运行时探测（不人工声明基数——错误的基数比没有基数更危险，继承 customer_rag 的既有判断）。
- 校验发生在两处：草稿编辑时（增量）、`confirm` 时（全量）。

---

## 5. 本体生命周期（草稿 / 确认）

```
checkout_draft ──▶ 编辑草稿 ──▶ confirm_ontology（原子发布）
                                    ├─ SHACL 式全量校验
                                    ├─ 数据影响分析（删除类型的实体去向）
                                    └─ 变更审计（change_log）
```

- **业务数据只能引用已确认版本**；约束的 subject/object 类型引用校验草稿版本（同一次草稿编辑会话内自洽）。
- `confirm` 是不可逆的破坏性操作，确认框列出「这次改了什么 + 数据影响」。
- 不引入 semantica 的分支/提案模型——draft/confirm 覆盖实用子集，多人并行编辑场景出现时再评估。

---

## 6. 两条写入路径（共用一套已确认本体）

```mermaid
flowchart LR
    Doc["非结构化文档"] --> LLM["LLM 抽取"] --> Review["人工审核队列"] --> Graph[("图 + terms 镜像")]
    Table["关系型主数据表"] --> Map["列映射 确定性转换"] --> Graph
    Schema["已确认本体"] -.约束.-> LLM
    Schema -.约束.-> Map
```

- **抽取路径**：LLM 抽取 prompt 按租户已确认本体动态拼接；写入前再校验；schema 未确认则整段跳过。
- **ETL 路径**：分层管道（staging → projection → 写入）+ 写入前全量主键查重、冲突整体失败；支持源端删除传播
  （mark-and-sweep，只扫 `source='etl'`，配防误删安全阀）。
- **人工编辑独立成层**：`term_edits` 表承载人工编辑，读路径走「管道产出 + 编辑」的合并视图。
- 三者（抽取/ETL/人工）的产出全部打溯源，`source` 字段只在创建时写入。

---

## 7. 确定性推理引擎

**这是从 semantica 引入的「新肌肉」，也是本项目与纯 RAG 的关键差异。**

- **规则来源**：已确认本体（层级传递、域/范围推断）+ 用户声明的业务规则（Datalog）。
- **执行**：前向链推理，Rete 网络优化增量重算。
- **解释**：每条推断带**推导路径**（`边 X ← 规则 R ← 事实 F1, F2`），可逐层展开。
- **物化 + 真值维护**：推断结果物化进图时打 `derived` 标记；事实变更时撤销失效推断（不静默残留）。
- **LLM 不参与推理**：LLM 只做抽取/归纳这类「可被核验」的模糊任务；推理做「必须正确、必须解释」的严格演算。

```mermaid
flowchart LR
    Onto["已确认本体"] --> Compile["规则编译"]
    Rules["业务规则(Datalog)"] --> Compile
    Compile --> Rete["Rete 前向链"]
    Facts["事实(带溯源)"] --> Rete
    Rete --> Inferred["推断(derived + 推导路径)"]
    Inferred --> Materialize["物化进图"]
    Materialize --> Explain["解释路径生成器"]
```

---

## 8. 溯源（PROV-O）与双时态

- 每条事实/边带 PROV-O 语义：`wasAttributedTo`（作者/来源）、`wasGeneratedBy`（活动/管道步骤）、
  `wasDerivedFrom`（上游数据）、`wasInformedBy`（决策依据）。
- 溯源是**结构的一部分**，不是事后日志——「为什么」的答案从数据模型直接掉出来。
- 双时态让「截至某时刻」的审计查询成为一等能力，而不是只能看当前值。

---

## 9. 知识管线

```
摄取 → 解析 → 规范化 → 分块 → 抽取 → 冲突检测 → 消解 → 建图 → 本体/推理/溯源/治理
```

- **分块**：结构感知 + 实体感知（semantica 的 entity_aware 思想）+ parent-child + 兜底切分。
- **冲突检测**：多源冲突被**标记**而不是静默覆盖（semantica 的核心承诺）。
- **消解**：近似重复检测 + 实体合并，合并保溯源。
- 全管线每个阶段都产出/保留溯源。

---

## 10. 检索与问答

- **混合检索**：原始 query 向量 + 改写 query 向量 + BM25 三路 RRF 融合 + Rerank 精排。
- **术语安全网（TermGuard）**：Planner 之前词典命中专有名词就**强制**注入图谱子图上下文，不依赖 LLM 自主判断。
- **图谱查询工具**：已知实体查关联 / 按条件反查 / 展开邻居，字段与关系先按已确认本体校验再拼查询。
- **决策智能（引入自 semantica）**：把「这次为什么这么答」记成决策对象，带因果链与先例检索。

---

## 11. 可见性 / 治理

知识条目不默认「租户内全可见」：带受众（audience）/ 作用域（scope）、发布生命周期（published/withdrawn/
superseded）、评审日期与时间窗、归属与组织树。撤回的、不可见的、超出时间窗的知识**不进入检索与推理的证据链**。

---

## 12. 多租户与安全

- `tenant_id` 唯一隔离维度；租户注册表 + 启停（只停用不删除）。
- RBAC：`admin`（跨租户）/ 成员（单租户）；登录失败不区分原因（防用户名枚举）；限流；CSRF。
- 输入输出安全：PII / 敏感词 / prompt injection。

---

## 13. 存储与多后端

| 层 | 生产 | 本地开发 | 抽象 |
| --- | --- | --- | --- |
| 治理/镜像 | PostgreSQL | SQLite | `SessionFactory` |
| 图 | Neo4j | Neo4j(容器) / 内存假实现 | `GraphBackend` |
| 向量 | pgvector | 跳过 | `VectorBackend`（可选） |
| 会话/队列 | Redis | 内存 | `SessionStore` |

多后端可插拔：业务代码面向抽象，不 import 具体驱动。

---

## 14. 标准互操作

用 `rdflib` 做**导出**（非操作存储）：本体 → OWL；约束 → SHACL；事实/溯源 → PROV-O + RDF(Turtle/JSON-LD)。
这满足 semantica 承诺的「零厂商锁定 + 标准互操作」，同时避免把操作存储押在 RDF 三元组上带来的工程成本。

---

## 15. 前端（SvelteKit）

- **知识浏览器**：交互式图谱（sigma.js / 自研 svelte 图组件）+ 实体/关系/溯源/时间轴探索。
- **本体工作台**：实体类型/关系类型/约束/词汇表四个面板 + 草稿/确认 + diff + 影响分析。
- **数据接入**：文档上传、表格 ETL、数据库导入。
- **审核/治理**：待审关系、疑似重复、发布/撤回/取代、受众与时间窗。
- **问答**：流式问答 + 来源引用 + 决策解释（推理路径/溯源）。

导航按**数据依赖顺序**排列（先本体，后数据，再审核，最后查询），空状态告诉用户「该先去哪」。

---

## 16. 目录结构

```
backend/ontic/
  main.py            FastAPI 入口
  config.py          配置（pydantic-settings）
  db.py              SQLAlchemy 引擎/会话
  api/               路由（health / tenants / ontology / entities / reasoning / provenance / ...）
  domain/            领域服务（本体生命周期 / 实体 / 双写入 / 治理 / 智能发现）
  graph/             图后端抽象（base / neo4j / age）
  reasoning/         确定性推理引擎（Datalog/Rete + 解释路径）
  provenance/        PROV-O 溯源
frontend/src/
  routes/            SvelteKit 路由（/ 前台，/admin 后台）
  lib/               共享组件与 API 客户端
```

> 代码落地的分阶段计划见 [docs/ROADMAP.md](ROADMAP.md)。
