# Ontic · 应用扩展 Roadmap（账号 · 文档 · OWL · 应用）

> 针对 [REQUIREMENTS-APP-ACCOUNT.md](REQUIREMENTS-APP-ACCOUNT.md) 的落地路线，**排除第 5 章「本体扩展：Action」**
> （该模块已部分落地：`action_types`/`action_runs` 表 + `domain/actions.py` + `api/actions.py` + 前端页，
> 本次不扩展，但 R5 会复用它作为 Agent 的工具源）。
>
> 延续 [ROADMAP.md](ROADMAP.md) 的纪律：测试先行、不静默失败、LLM 步骤有规则兜底、溯源一等公民、
> `tenant_id` 唯一隔离维度。

---

## 0. 已定决策（拍板记录）

| 决策点 | 结论 |
| --- | --- |
| 认证改造后既有测试如何迁移 | **bootstrap admin token 一次性迁移**：新增登录 fixture，测试统一取 admin token 注入 `Authorization`，替换裸 `x_tenant_id` |
| 异步任务实现 | **内置 asyncio 先行**（零依赖、单进程够用），R6 再评估是否上 Redis/Celery |
| PDF 解析库 | **PyMuPDF**（`pymupdf`）：速度快、能抽结构（页/标题），扫描件 OCR 作为后续可选能力 |

---

## 1. 现状盘点

| 模块 | 现状 |
| --- | --- |
| P0 脚手架 / P1 本体+实���+溯源 / P2 推理 | ✅ 已落地（含冲突/消解/决策/双时态，测试全绿） |
| rdflib 导出 | ⚠️ 仅 PROV-O + SKOS + OWL 骨架（`provenance/export.py`）；完整 OWL 导出 + 导入缺失 |
| Action（第 5 章） | ⚠️ 已部分落地，本次排除 |
| 认证 / RBAC / 审计 | ❌ 裸 header 占位（`api/deps.py::current_tenant_id` 直接读 `x_tenant_id`） |
| 文档库 / 应用 | ❌ 完全没有 |

**关键依赖**：§2.3 要求把 `x_tenant_id` 换成 `JWT → account → account_tenants → tenant_id`。这是全局地基，
**必须第一个做（R0）**，否则后续文档/应用都建在「没有账号」的沙子上。

---

## 2. 阶段总览与依赖顺序

```mermaid
flowchart LR
    R0[R0 账号与认证] --> R1[R1 文档库 + 确定性 ETL]
    R0 --> R4[R4 应用数据层]
    R1 --> R2[R2 OWL 互操作]
    R1 --> R3[R3 LLM 抽取 + 审核]
    R4 --> R5[R5 Agent loop + SSE]
    R5 --> R6[R6 语音 + 日志/用量 + 配置 UI + 对象存储]
```

- R2 与 R1/R3 基本独立，可在 R1 后并行。
- R4 只做数据层，可与 R2/R3 并行（都只依赖 R0）。
- R5 依赖 R4（数据层）+ 既有 Action/图/推理。
- R6 是收尾增强，依赖 R5。

---

## 3. 各阶段详设

### R0 · 账号与认证（地基）——对应 §2

**目标**：替换裸 header 为 JWT 认证 + RBAC + 租户绑定 + 审计。

**新依赖**：`argon2-cffi`、`pyjwt`、`email-validator`、`python-multipart`。

**数据模型（新表）**：

| 表 | 字段（精简） |
| --- | --- |
| `accounts` | id, email(唯一), password_hash, name, role(`admin`/`user`), status(`active`/`disabled`), failed_attempts, locked_until, created_at, updated_at |
| `account_tenants` | account_id, tenant_id, role(`owner`/`member`) —— 复合主键 |
| `system_configs` | key(PK), value(JSON), is_secret(bool), updated_by, updated_at |
| `audit_logs` | id, tenant_id(可空), account_id, action, detail(JSON), ip, created_at |

`tenants` 表加 `owner_account_id`；启动时播种 bootstrap admin（邮箱/密码来自 env，缺省提供 dev 默认值）。

**领域/API 文件**：

- `domain/accounts.py`：argon2id 哈希、登录防枚举（不区分邮箱不存在/密码错误）、连续失败锁定、限流。
- `domain/auth.py`：access + refresh JWT、httpOnly Cookie、refresh 轮换、主动登出。
- `domain/rbac.py`：`require_admin` / `require_tenant_member`（账号 ↔ 租户校验）。
- `api/auth.py`、`api/accounts.py`、`api/audit.py`、改造 `api/tenants.py`、`api/deps.py`。

**API**：

```
POST /api/auth/login /logout /refresh
GET  /api/auth/me
POST/GET /api/accounts        PATCH /api/accounts/{id}
POST /api/accounts/{id}/tenants
GET  /api/tenants             # 当前账号可访问租户
GET/PUT /api/system/config    # admin
GET  /api/audit-logs          # admin
```

**改造点**：`deps.current_tenant_id` 改为 `JWT → account → account_tenants → 注入 tenant_id`；
所有管理操作写 `audit_logs`；删除/停用账号不物理删除其租户数据。

**前端**：登录页 + 账号管理页 + 系统配置页。

**验收（exit criteria）**：
- 登录得 httpOnly Cookie；`me` 返回所属租户；跨租户访问被拒。
- 管理操作有审计记录；连续失败触发锁定。
- **既有 28+ 测试全部迁移到 bootstrap admin token 后仍绿**（login fixture 一次到位）。

---

### R1 · 文档库 + 确定性 ETL —— 对应 §3（先无 LLM）

**目标**：上传 / 解析 / 分块 + Excel/CSV 确定性导入实体与事实。

**新依赖**：`pymupdf`、`python-docx`、`openpyxl`、`markdown-it-py`、`python-multipart`（若 R0 未引入）。

**数据模型（新表）**：

| 表 | 字段（精简） |
| --- | --- |
| `documents` | id, tenant_id, app_id(可空), title, file_name, file_type(`pdf`/`docx`/`xlsx`/`md`/`csv`/`txt`/`html`), file_size, mime_type, storage_key, checksum(sha256), status, version, uploaded_by, created_at, updated_at |
| `document_chunks` | id, document_id, tenant_id, chunk_index, content, start/end_offset, page_num, heading_path(JSON), token_count |
| `ingestion_jobs` | id, tenant_id, document_id, type(`etl`/`extraction`), steps(JSON), status, error, started_at, finished_at |
| `etl_mappings` | id, tenant_id, document_id, sheet, column_mappings(JSON), node_key_template, created_at |

`documents.status` 生命周期：`uploaded → parsing → chunking → extracting → review → ready / error`。

**存储（Store）**：本地磁盘 dev（`storage.driver` 预留）；sha256 去重复用对象；版本递增、旧对象保留；魔数白名单 + 大小上限。

**解析/分块**：
- PDF → PyMuPDF 文本层 + 标题层级；扫描件 OCR 后续可选。
- Word → python-docx；Markdown → markdown-it-py；Excel/CSV → openpyxl/pandas；TXT/HTML 直接/去标签。
- 结构感知分块：`heading_path` 层级、parent-child 引用、可配置 `chunk_size`/`chunk_overlap`。

**ETL 路径**：列映射向导 → 预览 → 执行 → **复用既有实体/事实写路径**落库，`source='etl'` + PROV-O；
按 `node_key` 幂等；整体失败回滚；mark-and-sweep 源端删除传播后续加安全阀。

**异步**：内置 asyncio 后台任务 + `ingestion_jobs` 进度（SSE 推送）；失败可重试、错误写入 job。

**API**：

```
POST /api/documents · GET /api/documents · GET/DELETE /api/documents/{id}
POST /api/documents/{id}/reparse
GET  /api/documents/{id}/chunks
GET  /api/documents/{id}/progress   # SSE
POST /api/etl/mappings · POST /api/etl/mappings/{id}/run
```

**前端**：文档库列表 / 上传 / 分块查看 / ETL 映射向导。

**验收**：
- 上传 PDF/MD/XLSX → 解析分块可见，`heading_path` 正确。
- XLSX 确定性导入成实体/关系，带溯源；重复导入幂等不产生重复实体。

---

### R2 · OWL 互操作 —— 对应 §4（可与 R1 并行）

**目标**：本体 OWL 标准交换层（完整导出 + 导入）。

**依赖**：`rdflib`（已有）。

**数据模型**：
- `documents.file_type` 增 `owl`/`ttl`/`rdf`（OWL 文档也走文档库存储/版本/校验）。
- 新表 `ontology_imports`：id, tenant_id, document_id, imported_term_types, imported_relation_types, imported_constraints, status, error, imported_by, created_at。

**导出**（在 `provenance/export.py` 基础上扩，不另起炉灶）：
`term_type→owl:Class`、`extra_fields→DatatypeProperty`、`relation_type→ObjectProperty`、
`constraint→domain/range`、`vocabulary→skos`；格式 turtle/rdfxml/jsonld。

**导入**：`rdflib` 解析 → 映射回本体**草稿** → 全量校验 → 差异预览 → apply 走既有 confirm 生命周期；
同名冲突 → 覆盖/跳过/重命名（导入前预览差异）；失败**整体回滚**。

**API**：

```
POST /api/ontology/export/owl       # ?format=turtle|rdfxml|jsonld
POST /api/ontology/import/owl       # 上传 OWL → 草稿（返回差异预览）
POST /api/ontology/imports/{id}/apply
GET  /api/ontology/imports[/{id}]
```

**验收**：导出 turtle 可被第三方消费；导入 OWL 生成草稿，apply 后写确认本体，冲突有预览差异。

---

### R3 · LLM 抽取 + 审核工作台 —— 对应 §3.5 路径 B

**目标**：PDF/Word/MD 走 LLM 抽取 → 人工审核 → 写图。

**依赖**：`httpx`（已有）+ OpenAI 兼容客户端（配置取自 `system_configs` 的 `llm.*`）。

**数据模型**：

| 表 | 字段（精简） |
| --- | --- |
| `extraction_batches` | id, tenant_id, document_id, status, created_at |
| `extraction_candidates` | id, batch_id, tenant_id, kind(`entity`/`relation`), subject_name, term_type, relation_type, object_name, confidence, source_text, page/chunk_ref, evidence_tier, status(`pending`/`approved`/`rejected`/`merged`), reviewed_by, reviewed_at |

**抽取**：按已确认本体动态拼 prompt；候选带 confidence + 原文逐字引用（page/chunk）；
`evidence_tier`（`corroborated`/`located`/`inferred`）**由确定性代码算，不由 LLM 自报**。

**审核工作台**：批量通过/拒绝/合并/逐条修正；实时提示近似重复（复用 `domain/resolution.py`）与事实冲突
（复用 `domain/conflicts.py`）；通过后写图，`source='review'` + `wasDerivedFrom` 指向源文档。

**API**：

```
GET  /api/extraction/candidates
POST /api/extraction/candidates/{id}/approve
POST /api/extraction/candidates/{id}/reject
PATCH /api/extraction/candidates/{id}
```

**验收**：文档 → 候选进队列 → 审核 → 写图带完整溯源；证据档位由代码计算。

---

### R4 · 应用数据层 —— 对应 §6.1/§6.5/§6.6（先只做数据）

**目标**：应用 CRUD + 会话/消息 + 分享链接（**不做 Agent loop**）。

**数据模型**：

| 表 | 字段（精简） |
| --- | --- |
| `apps` | id, tenant_id, name, description, system_prompt, model_config(JSON), tools(JSON), knowledge_scope(JSON), visibility(`private`/`public`), share_slug(唯一), share_enabled, created_by, created_at, updated_at |
| `chat_sessions` | id, app_id, tenant_id, account_id(可空=匿名分享), title, created_at, updated_at |
| `chat_messages` | id, session_id, run_id(可空), app_id, tenant_id, role(`user`/`assistant`/`tool`), content_type, content, meta(JSON), tokens, created_at |
| `agent_runs` | id, app_id, session_id, tenant_id, account_id, input, steps(JSON), output, status, latency_ms, token_usage(JSON), error, started_at, finished_at |
| `app_usage_events` | id, app_id, tenant_id, event_type(`ask`/`tool_call`/`retrieval`/`error`), detail(JSON), created_at |

**API**：

```
POST/GET /api/apps · GET/PATCH/DELETE /api/apps/{id}
GET  /api/apps/{id}/sessions
GET  /api/sessions/{id}/messages?before=<cursor>&limit=20   # 游标翻页
POST /api/apps/{id}/share
GET  /s/{slug}   # 分享落地页（匿名只读）
```

**前端**：应用管理页、会话列表页、分享落地页。

**验收**：建应用 → 开分享 → 匿名可访问落地页；消息游标翻页正确。

---

### R5 · Agent loop + SSE 流式 —— 对应 §6.2/§6.3/§6.6-6.10（无语音）

**目标**：意图 → DST → 工具 → 召回 → 渲染 → LLM 总结 → SSE 流式。

**复用**：Action 定义（已存在，作工具源）+ 图遍历 + 推理 + 溯源 + R4 数据层。

**确定性优先**：TermGuard 词汇表/实体命中先于 LLM；`fact_query`/`entity_lookup` 确定性直答；
意图低置信进澄清不硬猜；工具选择确定性路由优先，否则 LLM function calling 从已确认 Action 列表选。

**降级容错**：LLM 不可用但确定性步骤能答 → 返回确定性答案标 `degraded`；否则明确报错不编造。

**SSE 协议**：`intent / tool / retrieval / render / answer_delta / answer_done / error`；`Last-Event-ID` 断线续传。

**日志**：每轮写 `agent_runs.steps` + `app_usage_events`。

**前端**：对话页（SSE 消费）+ Markdown 渲染（sanitize + URL 白名单）。

**验收**：提问 → 流式答案带引用；确定性问题直接渲染不编造；run 日志记录完整轨迹。

---

### R6 · 语音 + 运行日志/用量 + 系统配置 UI + 对象存储 —— §2.4/§6.4/§6.7/P-A7

- **语音**：远端 STT（OpenAI Whisper 兼容，`stt.*` 配置）→ 文本进同一 loop；音频元信息入 `message.meta`。
- **运行日志/用量**：管理端日志页（按时间/状态/意图过滤 + 完整轨迹）+ 聚合（问次数/工具命中率/延迟/错误率）。
- **系统配置 UI**：配置 API 已在 R0，补前端页面。
- **对象存储**：`storage.driver`（local → S3/MinIO/OSS/COS），文档对象可迁至对象存储。
- **重新评估**：此阶段再决定是否引入 Redis/Celery 替换内置 asyncio。

**验收**：语音输入 → 答案；admin 看日志/统计；配置走 UI；S3 可存文档。

---

## 4. 贯穿纪律（每阶段都守）

1. 测试先行，否定式断言真变红。
2. 不静默失败：读取失败 ≠ 无数据。
3. LLM 步骤必有规则兜底；分档/推理由确定性代码算，不由 LLM 自报。
4. 溯源一等公民，不事后补。
5. `tenant_id` 唯一隔离，一处漏过滤即缺陷。

## 5. 明确排除 / 后置

| 方向 | 状态 |
| --- | --- |
| 第 5 章 Action 扩展 | 本次排除（已部分落地，不扩展） |
| 扫描件 OCR | 后置可选（PyMuPDF 文本层先行） |
| mark-and-sweep 源端删除传播 | R1 后续加安全阀 |
| Redis/Celery 队列 | R6 再评估 |
