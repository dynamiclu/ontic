# Ontic 需求规格说明（账号 · 文档接入 · 应用）

> 本文是 Ontic 从「本体管理 + 知识图谱」扩展为「企业级知识库管理中台」的需求定稿。
> 延续既有纪律：`tenant_id` 唯一隔离、溯源一等公民、确定性优先（LLM 只做可核验的模糊任务）、
> 不静默失败。领域术语见 `CONTEXT.md`，既有架构见 `docs/ARCHITECTURE.md`。

---

## 0. 文档目的与范围

| 模块 | 目标 |
| --- | --- |
| **账号管理** | 邮箱登录、管理员/普通用户、账号↔多租户、系统配置（LLM URL 等） |
| **文档管理** | PDF / Word / Excel / Markdown（及 CSV/TXT/HTML）录入，转成实体与事实 |
| **本体 OWL 互操作** | 本体 OWL 文档的导入与导出（标准交换层） |
| **本体 Action（动作）** | 本体一等动作类型（Palantir 风格），独立成 [REQUIREMENTS-ACTION.md](REQUIREMENTS-ACTION.md) |
| **应用管理** | 一个租户多应用，Agent loop 流式问答，文本/语音输入，分享链接，运行日志 |

阅读顺序建议：账号（地基）→ 文档接入（知识来源）→ 应用（消费端）。

---

## 1. 整体架构

```
前端 SvelteKit
  知识浏览器 / 本体工作台 / 文档库 / 审核工作台 / 应用对话 / 账号与系统管理
        │
FastAPI（认证授权 · RBAC · 多租户门禁 · SSE 流式）
        │
┌───────────────┬───────────────────────┬────────────────────────┐
│ 账号域        │ 知识接入域             │ 应用域（Agent）         │
│ accounts      │ 解析→分块→抽取→审核   │ 意图→DST→工具→召回→渲染→总结 │
│ account_tenant│ 确定性 ETL（Excel）    │ chat_sessions/messages   │
│ system_config │ LLM 抽取（PDF/Word/MD）│ agent_runs 运行日志      │
└───────────────┴───────────────────────┴────────────────────────┘
        │
本体（实体类型 / 关系类型 / 约束 / 词汇表 / 动作类型 Action）/ 实体 / 事实 / 溯源 / 推理 / 图遍历 / 冲突消解 / 时间旅行（既有核心）
        │
存储：PostgreSQL+pgvector / Neo4j·AGE / 对象存储(S3兼容) / SQLite(dev) / Redis(队列)
```

---

## 2. 账号管理

### 2.1 数据模型（新表）

| 表 | 字段 |
| --- | --- |
| `accounts` | id, email(唯一), password_hash, name, role(`admin`/`user`), status(`active`/`disabled`), failed_attempts, locked_until, created_at, updated_at |
| `account_tenants` | account_id, tenant_id, role(`owner`/`member`) —— 复合主键 |
| `system_configs` | key(PK), value(JSON), is_secret(bool), updated_by, updated_at |
| `audit_logs` | id, tenant_id(可空), account_id, action, detail(JSON), ip, created_at |

`tenants` 表增加 `owner_account_id`。

### 2.2 认证与会话

- **邮箱 + 密码**登录；密码 `argon2id` 哈希。
- 登录成功签发 **JWT**（access 短时效 + refresh 长时效），前端存 httpOnly Cookie。
- **登录失败不区分「邮箱不存在/密码错误」**（防枚举）；连续失败 N 次锁定一段时间；限流。
- 密码策略（可配置）：最小长度、复杂度、过期；密码重置走邮箱验证码。
- 会话：单点登录可选、主动登出、refresh 轮换。

### 2.3 RBAC

| 角色 | 权限 |
| --- | --- |
| **admin** | 全局：增删改/启停账号、分配租户、管理所有租户内容、配置系统、查看全量日志 |
| **user** | 仅所属租户：本体/实体/文档/应用的全套操作、查看本租户运行日志；不可跨租户、不可配系统 |

- 现有裸 header 的 `current_tenant_id` 替换为：**JWT → account → 校验 `account_tenants` → 注入 tenant_id**。
- 删除/停用账号不物理删除其创建的租户数据（保留审计可追溯）。
- 所有管理操作写 `audit_logs`。

### 2.4 系统配置（admin）

`system_configs` 承载（敏感值加密 + 掩码回显）：

| key | 说明 |
| --- | --- |
| `llm.base_url` / `llm.api_key` / `llm.model` | 大模型 OpenAI 兼容端点 |
| `llm.embedding_model` | 向量模型（向量后端落地后启用） |
| `stt.base_url` / `stt.api_key` / `stt.model` | 语音转文本远端模型 |
| `storage.driver` / `storage.s3_*` | 对象存储 |
| `security.cors_origins` / `security.rate_limit` | 安全策略 |

应用级 `apps.model_config` 可覆盖模型/温度等参数，但 URL/key 仍取自系统配置。

### 2.5 API 清单

```
POST /api/auth/login /logout /refresh
GET  /api/auth/me                      # 当前账号 + 所属 tenants
POST /api/accounts                     # admin 建账号
GET  /api/accounts                     # admin 列表（分页/搜索）
PATCH /api/accounts/{id}               # 改角色/启停/重置密码
POST /api/accounts/{id}/tenants        # 分配租户
GET  /api/tenants                      # 当前账号可访问租户
GET/PUT /api/system/config             # admin 系统配置
GET  /api/audit-logs                   # admin 审计日志
```

---

## 3. 文档管理（存储 / 解析 / 分块 / 录入 —— PDF / Word / Excel / Markdown）

> 这是把「外部资料」变成「可问答、可溯源知识」的入口，落到既有「两条写入路径」：
> **确定性 ETL**（结构化）与 **LLM 抽取 + 人工审核**（非结构化）。

### 3.1 数据模型

| 表 | 字段 |
| --- | --- |
| `documents` | id, tenant_id, app_id(可空), title, file_name, file_type(`pdf`/`docx`/`xlsx`/`md`/`csv`/`txt`/`html`), file_size, mime_type, storage_key, checksum(sha256), status, version, uploaded_by, created_at, updated_at |
| `document_chunks` | id, document_id, tenant_id, chunk_index, content, start/end_offset, page_num, heading_path(JSON), token_count |
| `ingestion_jobs` | id, tenant_id, document_id, type(`etl`/`extraction`), steps(JSON), status, error, started_at, finished_at |
| `extraction_batches` | id, tenant_id, document_id, status, created_at |
| `extraction_candidates` | id, batch_id, tenant_id, kind(`entity`/`relation`), subject_name, term_type, relation_type, object_name, confidence, source_text, page/chunk_ref, evidence_tier, status(`pending`/`approved`/`rejected`/`merged`), reviewed_by, reviewed_at |
| `etl_mappings` | id, tenant_id, document_id, sheet, column_mappings(JSON), node_key_template, created_at |

`documents.status` 生命周期：`uploaded → parsing → chunking → extracting → review → ready / error`。

### 3.2 文档存储（Store）

- **对象存储**：本地磁盘（dev）或 S3 兼容（MinIO / 阿里 OSS / 腾讯 COS）；`documents.storage_key` 存对象路径，原始文件不落关系库。
- **去重**：上传算 `sha256`，同 hash 复用已有对象，不重复存储。
- **版本**：重传生成新版本，旧版本对象保留，`documents.version` 递增。
- **分块存储**：`document_chunks.content` 落库供召回/引用；块元数据（page/offset/heading_path）指向原文位置。
- **生命周期**：删除文档 → 对象进入回收/归档策略；`documents.status` 与对象清理联动。
- **安全**：类型白名单（魔数校验）、大小上限、可选病毒扫描、对象防直链（签名 URL 访问）。

### 3.3 文档解析（Parse）

| 格式 | 解析方式 | 保留结构 |
| --- | --- | --- |
| **PDF** | 文本层提取（PyMuPDF/pdfplumber）；扫描件走 OCR（可配置云端 OCR） | 页、标题层级 |
| **Word(.docx)** | python-docx | 标题层级、表格 |
| **Markdown** | 解析 heading/list/code/fence | 标题路径、列表层级 |
| **Excel(.xlsx)/CSV** | openpyxl/pandas | sheet、行列、表头 |
| **TXT/HTML** | 直接/去标签 | 段落 |

### 3.4 分块（Chunk）

- **结构感知**：按标题层级/段落切，`heading_path` 记录层级路径。
- **实体感知**：不切碎已知实体（结合词汇表/已有实体）。
- **parent-child**：父子块引用，供召回时上溯。
- 可配置 `chunk_size` / `chunk_overlap`。

### 3.5 两条写入路径

#### 路径 A：确定性 ETL（结构化 Excel/CSV）

流程：上传 → 选 sheet → **列映射向导**（列 ↔ 实体类型/字段/关系、node_key 生成规则）→ 预览 → 执行导入 → 实体/事实落库。

- **无 LLM、无幻觉**，正确性由映射保证；`source='etl'`。
- 支持：增量导入（按 node_key 幂等）、源端删除传播（mark-and-sweep，只扫 `source='etl'`，配防误删安全阀）、整体失败回滚。
- 落库前做：主键查重、SHACL 式约束校验、冲突标记。

#### 路径 B：LLM 抽取 + 人工审核（PDF/Word/Markdown）

流程：上传 → 解析 → 分块 → **按已确认本体动态拼 prompt** 抽取 → 候选进审核队列 → 审核 → 写图。

- 抽取输出：候选实体（name → 建议 term_type / node_key）、候选关系（subject → relation → object）。
- 每条候选带 **confidence + 原文逐字引用（page/chunk）**。
- 写库前必须人工审核（继承「LLM 抽取写入前必须过人工审核队列」）。
- 证据三档（复用智能发现）：`corroborated` / `located` / `inferred`，**tier 由确定性代码算，不由 LLM 自报**。

### 3.6 审核工作台（前端）

- 候选队列：按文档/批次/证据档位过滤，批量通过/拒绝。
- **逐条修正**：改实体名、改类型、改关系、改 node_key。
- 审核时实时提示：与现有实体的**近似重复**（建议合并）、与现有事实的**冲突**（提示，不静默覆盖）。
- 通过后写图并打溯源（`source='review'`，`wasDerivedFrom` 指向源文档）。

### 3.7 溯源与治理

- 每个实体/事实的 provenance 指向**源文档 + 页/块**；问答答案附「来自哪个文档哪一页」。
- 文档删除策略：删除文档 → 其派生的 `source='review'` 事实标记（或级联下线），保留审计。
- 文档版本：重传生成新版本，旧版本保留，`documents.version` 递增。

### 3.8 异步任务

- `ingestion_jobs` 记录解析/分块/抽取每步进度；后台执行（队列：Redis/Celery 或内置 asyncio）。
- 进度经 SSE/WebSocket 推给前端；失败可重试，错误写入 job。

### 3.9 API 清单

```
POST /api/documents                    # 上传（multipart）
GET  /api/documents                    # 列表（分页/类型/状态过滤）
GET  /api/documents/{id}               # 详情
DELETE /api/documents/{id}             # 删除
POST /api/documents/{id}/reparse       # 重新解析/分块
POST /api/documents/{id}/extract       # 触发 LLM 抽取
GET  /api/documents/{id}/chunks        # 分块
GET  /api/documents/{id}/progress      # 处理进度(SSE)

GET  /api/extraction/candidates        # 审核队列
POST /api/extraction/candidates/{id}/approve
POST /api/extraction/candidates/{id}/reject
PATCH /api/extraction/candidates/{id}  # 修正

POST /api/etl/mappings                 # 保存 Excel 列映射
POST /api/etl/mappings/{id}/run        # 执行导入
```

---

## 4. 本体 OWL 互操作（录入 / 导出）

> 本体的**标准交换层**（区别于第 3 章的实体/事实级文档录入）。OWL = Web Ontology Language。
> 把已确认本体导出为 OWL 供第三方工具消费；把外部 OWL 文档导入为草稿本体，走既有 confirm 生命周期。

### 4.1 导出（Export）

| Ontic | OWL |
| --- | --- |
| 实体类型 term_type | `owl:Class` + `rdfs:label` + `rdfs:comment` |
| extra_fields 字段 | `owl:DatatypeProperty`（domain=Class，range=xsd:string/integer/decimal） |
| 关系类型 relation_type | `owl:ObjectProperty` |
| 约束 allowlist | `rdfs:domain` / `rdfs:range`（或另出 SHACL 形状） |
| 词汇表 concept | `skos:Concept` + `skos:altLabel` / `skos:broader`（已有） |
| node_key_template / description | 自定义注释属性 |

- 输出格式：Turtle / RDF-XML / JSON-LD；可合并或分文件导出 OWL + SHACL + SKOS。

### 4.2 录入（Import）

用 `rdflib` 解析 OWL/RDF（Turtle / RDF-XML / N-Triples / JSON-LD），映射回 Ontic：

| OWL | Ontic |
| --- | --- |
| `owl:Class` | 实体类型（写入 draft） |
| `owl:ObjectProperty` + domain/range | 关系类型 + 约束（allowlist） |
| `owl:DatatypeProperty` | 实体类型 extra_fields（range → string/number/integer） |
| `rdfs:label` / `rdfs:comment` | 展示名 / 描述 |
| `rdfs:subClassOf` | 词汇表 broader 层级 |
| `skos:Concept` | 词汇表 |

- 校验：关系类型名 `^[A-Z][A-Z0-9_]{0,63}$`、字段名、value_type 白名单、约束组合。
- 导入为**草稿**，经 confirm 做全量校验 + 数据影响分析。
- 溯源：记录「来自哪个 OWL 文档」；导入失败**整体回滚**，不静默半导入。
- 冲突处理：同名类型已存在 → 覆盖 / 跳过 / 重命名（导入前预览差异）。
- 支持按命名空间/前缀过滤导入范围。

### 4.3 数据模型

- `documents.file_type` 增 `owl` / `ttl` / `rdf`（OWL 文档也走文档库的存储/版本/校验）。
- 新增 `ontology_imports`：id, tenant_id, document_id, imported_term_types, imported_relation_types, imported_constraints, status, error, imported_by, created_at。

### 4.4 API 清单

```
POST /api/ontology/export/owl            # 导出（?format=turtle|rdfxml|jsonld）
POST /api/ontology/import/owl            # 上传 OWL → 草稿（返回差异预览）
POST /api/ontology/imports/{id}/apply    # 确认应用导入
GET  /api/ontology/imports               # 导入历史
GET  /api/ontology/imports/{id}          # 导入结果
```

---

## 5. 本体扩展：Action（动作类型）

> 已独立成 **[REQUIREMENTS-ACTION.md](REQUIREMENTS-ACTION.md)**，含完整实现规格（数据模型 / 校验规则 / 执行方式 / 生命周期 / API）。

---

## 6. 应用管理（tenant → 多应用 → Agent 流式问答）

### 6.1 数据模型

| 表 | 字段 |
| --- | --- |
| `apps` | id, tenant_id, name, description, system_prompt, model_config(JSON), tools(JSON), knowledge_scope(JSON), visibility(`private`/`public`), share_slug(唯一), share_enabled, created_by, created_at, updated_at |
| `chat_sessions` | id, app_id, tenant_id, account_id(可空=匿名分享), title, created_at, updated_at |
| `chat_messages` | id, session_id, run_id(可空), app_id, tenant_id, role(`user`/`assistant`/`tool`), content_type(`text`/`markdown`/`image`/`video`), content, meta(JSON), tokens, created_at |
| `agent_runs` | id, app_id, session_id, tenant_id, account_id, input, steps(JSON), output, status, latency_ms, token_usage(JSON), error, started_at, finished_at |
| `app_usage_events` | id, app_id, tenant_id, event_type(`ask`/`tool_call`/`retrieval`/`error`), detail(JSON), created_at |

### 6.2 Agent Loop（每轮）

```
输入(文本/语音转写)
 → ① 意图识别 → ② DST → ③ 工具调用 → ④ 本体知识召回 → ⑤ 数字渲染 → ⑥ 大模型总结 → ⑦ 流式输出
```

| 步骤 | 处理 | 确定性 |
| --- | --- | --- |
| ① 意图识别 | 词典/本体命中优先，LLM 兜底分类 | 混合 |
| ② DST | 槽位填充、实体消歧（解析成 node_key）、多轮指代消解 | 规则 + LLM 消歧 |
| ③ 工具调用 | 执行本体中已确认的 Action Types（实体查询/邻居路径/推理/state_at/决策追溯等） | 确定性 |
| ④ 本体召回 | 取子图（实体+关系+事实+PROV-O+本体约束），术语归一 | 确定性 |
| ⑤ 数字渲染 | 数值→表格/卡片、时序→折线图、关系→子图 | 确定性 |
| ⑥ 大模型总结 | 系统提示 + 接地上下文 + 渲染结果 + 历史 → 自然语言答案 | LLM（带引用） |
| ⑦ 流式输出 | SSE 分类型事件推送 | — |

每步结果写 `agent_runs.steps`，复用 PROV-O 溯源；「本次为什么这么答」可记成决策对象。

### 6.3 流式协议（SSE）

| event | 内容 |
| --- | --- |
| `intent` | {intent, slots} |
| `tool` | {name, args, status} |
| `retrieval` | {entity_count, relation_count} |
| `render` | {kind, content}（table/chart/image） |
| `answer_delta` | {text}（Markdown 增量） |
| `answer_done` | {run_id, citations} |
| `error` | {code, message} |

断线重连：`Last-Event-ID` 续传；超时可中断。

### 6.4 输入：文本 + 语音

语音上传音频 → 远端 STT（`stt.*` 配置，OpenAI Whisper 兼容）→ 文本 → 同一 loop；音频元信息记入 `message.meta`。

### 6.5 Chat 历史 + 滑动翻页

- `GET /apps/{id}/sessions`（会话列表，更新时间倒序）。
- `GET /sessions/{id}/messages?before=<cursor>&limit=20`：游标翻页，前端上滑加载。

### 6.6 分享链接（类 Dify）

`share_slug` + `share_enabled` 开启后 `GET /s/{slug}` 匿名只读问答；分享会话 `account_id` 为空但 run 日志仍记录。

### 6.7 运行日志 + 问答情况

- `agent_runs` 主日志：每次问答一条，含 loop 每步耗时/工具/错误/token。
- 管理端日志页：按时间/状态/意图过滤，点开看完整轨迹（如决策因果链）。
- `app_usage_events` 聚合：问次数、工具命中率、平均延迟、错误率。

### 6.8 Markdown 渲染（文本/图片/视频）

答案统一 Markdown：文本/表格/代码块；图片 `![](url)`（数字渲染图表或用户上传图）；视频 `<video>`/iframe 嵌入。渲染前 sanitize + URL 白名单防 XSS。

### 6.9 API 清单

```
POST/GET /api/apps · GET/PATCH/DELETE /api/apps/{id}
POST /api/apps/{id}/chat                 # SSE
GET  /api/apps/{id}/sessions
GET  /api/sessions/{id}/messages
POST /api/apps/{id}/share
GET  /s/{slug}                           # 分享落地页
GET  /api/apps/{id}/runs[/{run_id}]
```

---

### 6.10 Agent Loop 详细协议（可落地）

#### 6.10.1 意图识别

意图类别（枚举）：

| 意图 | 说明 | 例子 |
| --- | --- | --- |
| `entity_lookup` | 查实体属性/详情 | 「三体是谁写的」 |
| `relation_query` | 查关系 | 「Alice 买过什么」 |
| `reasoning_qa` | 需要推理（路径/传递闭包） | 「A 和 C 有什么关系」 |
| `temporal_query` | 时间类 | 「截至 2024-06 三体价格多少」 |
| `fact_query` | 单一事实/数值 | 「三体价格」 |
| `meta_question` | 元问题 | 「你能做什么」 |
| `chitchat` | 闲聊 | — |
| `tool_request` | 触发某个动作 | 「把这个订单标记为已发货」 |

- 确定性优先：先做**词汇表/实体字典命中**（TermGuard），命中专有名词直接带 intent+slots，不调 LLM；未命中才 LLM 分类。
- 评测：意图分类准确率（标注集 + 混淆矩阵），接入 CI。

#### 6.10.2 DST（对话状态跟踪）

状态 schema（session 内持久）：

```json
{
  "intent": "relation_query",
  "slots": {
    "entity_refs": [{"mention": "张三", "node_key": "user_003", "term_type": "User", "confidence": 0.97}],
    "unresolved_mentions": [{"mention": "三体", "candidates": ["book_000", "book_001"]}],
    "literal_values": [{"key": "price", "value": 45}]
  },
  "history_summary": "…",
  "pending_clarification": {"question": "你指的是哪本《三体》？", "candidates": [{"node_key": "book_000", "label": "三体"}, {"node_key": "book_001", "label": "三体Ⅱ·黑暗森林"}]}
}
```

- **实体消歧**：mention → 候选 node_key（词汇表 altLabel + 标准名匹配 + 上下文打分）；唯一则直接解析，多候选进入澄清。
- **澄清策略**：最多追问 2 次；用户回复后重解析；仍无法消歧则降级为候选列表（不硬猜）。
- **跨轮指代消解**：「他/它/第一个」用上一轮 `entity_refs` 解析。

#### 6.10.3 工具调用协议

- 工具 = 本体已确认的 **Action Types**（第 5 章），其 `parameters` 即工具的 JSON Schema。
- **选择机制**：确定性路由优先（intent/slots 命中的 Action 直接选）；否则 LLM function calling 从已确认 Action 列表里选。
- **执行前校验**：LLM 选出的 Action 必须通过其 `validations`；参数类型/必填/`entity_ref` 解析成 node_key。
- **结果**：结构化返回，供下一步召回/渲染/总结使用；执行写 `action_runs`。

#### 6.10.4 降级与容错

| 场景 | 行为 |
| --- | --- |
| LLM 不可用/超时 | 若确定性步骤已能回答（工具+召回+渲染覆盖）→ 直接返回确定性答案，标记 `degraded`；否则返回明确错误，不编造 |
| 工具失败 | 重试 1 次 → 返回「工具失败 + 原因」 |
| 召回为空 | 明确返回「知识库中未找到」，不强行编造 |
| 意图/实体低置信 | 进入澄清，不硬猜 |
| 全程 | 每次 run 记 `agent_runs.status`（success/degraded/error）+ 每步 error |

#### 6.10.5 多轮上下文管理

- 组装给 LLM 的上下文：最近 N 轮（默认 8）+ 当前 DST slots + 召回接地片段。
- token 预算：预留系统提示 + 召回 + 输出空间；超预算先**摘要旧轮**（LLM 摘要缓存于 session）再截断。

#### 6.10.6 回答策略边界（何时直接回答 vs LLM 总结）

- **确定性直答**：`intent ∈ {fact_query, entity_lookup}` 且工具已返回唯一结果 → 直接渲染（LLM 只做可选润色，不改数据）。
- **LLM 总结**：需归纳/比较/解释/多事实综合 → LLM 生成，但必须带引用（cite 到文档/事实/溯源）。

---

## 7. 横切能力（贯穿各模块）

| 能力 | 落地 |
| --- | --- |
| **溯源** | 文档→实体/事实→问答引用，全链路 PROV-O，可导出 |
| **冲突检测** | 文档抽取/ETL 落库前标记冲突，不静默覆盖 |
| **实体消解** | 抽取候选与已有实体近似重复时建议合并，保溯源 |
| **治理** | 可见性/受众/发布撤回（沿用既有设计），撤回不进问答证据链 |
| **审计** | 账号操作、文档操作、应用问答，均有审计日志 |

---

## 8. 安全与非功能

- **认证安全**：argon2、JWT httpOnly、登录防枚举、限流、CORS/CSRF。
- **文件安全**：类型白名单校验（魔数）、大小上限、可选病毒扫描、对象存储防直链。
- **LLM 安全**：prompt injection 防护、输出 sanitize、敏感输入脱敏、PII 检测（可选）。
- **性能**：文档异步处理、抽取批量限流、问答 SSE 断线重连、图遍历分页。
- **可观测**：run 日志含耗时/token/错误；结构化日志 + trace id。

---

## 9. 分阶段落地路线图

| 阶段 | 内容 |
| --- | --- |
| **P-A1** | 账号 + 认证 + RBAC + 租户绑定 + 审计（地基） |
| **P-A2** | 文档库：上传/解析/分块 + Excel 确定性 ETL（先无 LLM） |
| **P-A2.5** | 本体 OWL 导入/导出（rdflib 标准互操作） |
| **P-A2.6** | 本体 Action（动作类型）定义 + 执行 + 溯源（Palantir 风格） |
| **P-A3** | LLM 抽取 + 审核工作台 + 溯源（接 LLM + 复用冲突/消解） |
| **P-A4** | 应用 CRUD + 会话/消息 + 分享链接（数据层） |
| **P-A5** | Agent loop + SSE 流式 + Markdown 渲染（接 LLM + 复用工具/召回） |
| **P-A6** | 语音输入 + 运行日志 + 用量统计 |
| **P-A7** | 数字渲染增强（图表/子图/视频嵌入）+ 系统配置 UI + 对象存储/S3 |

---

## 10. 术语表（新增）

| 术语 | 含义 |
| --- | --- |
| **应用 App** | 租户下可分享、可对话的问答应用 |
| **会话 Session** | 一次连续多轮对话 |
| **Agent Run** | 一次完整 Agent loop 执行轨迹（兼运行日志） |
| **数字渲染** | 把召回的数据/时序/关系确定性转成表格/图表/子图 |
| **抽取候选** | LLM 从文档抽出的待审核实体/关系 |
| **列映射** | Excel 列 ↔ 本体字段/关系的确定性映射 |
| **分享链接** | 应用匿名只读访问入口 |
| **动作类型 Action Type** | 本体中的一等可执行操作（参数/校验/结果/溯源），是 Agent 的工具来源 |
