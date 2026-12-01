# Ontic 需求与实现规格：本体 Action（动作类型）

> 对齐 Palantir Foundry 本体三要素：**Object Types / Link Types / Action Types**。
> Ontic 已有 Object（实体类型）+ Link（关系类型）+ 约束 + 词汇表；本文定义 **Action（动作类型）**：
> 一等本体对象，可定义 / 校验 / 执行 / 溯源，是 Agent 的工具来源。

---

## 1. 概念

- **动作类型 Action Type**：定义「能做什么、需要什么参数、返回什么、执行前要满足什么约束」。
- 例：`SET_PROPERTY(subject, predicate, object)`、`LINK_ENTITIES(subject, relation, object)`、
  `APPROVE_ORDER(order_id)`、`SEND_NOTIFICATION(user_id, message)`。

## 2. 数据模型

| 表 | 字段 |
| --- | --- |
| `action_types` | id, tenant_id, name(唯一), description, parameters(JSON), result_type, implementation(`deterministic`/`tool`/`llm`/`agent`), validations(JSON), status(`draft`/`confirmed`), created_at, updated_at |
| `action_runs` | id, tenant_id, action_id, app_id(可空), session_id(可空), account_id, input(JSON), output(JSON), status(`success`/`error`/`validation_failed`), error, latency_ms, provenance_id, started_at, finished_at |

- `parameters`：`[{name, value_type, required, default}]`；`value_type ∈ {string, number, integer, boolean, entity_ref}`（`entity_ref` 引用实体 node_key）。
- `result_type`：`none` / `string` / `number` / `boolean` / `object`。
- `validations`：执行前置校验规则列表，不通过则返回 `validation_failed`。

## 3. 校验规则（validations）

首版支持两种确定性校验（作用于被 `entity_ref` 参数引用的实体）：

```json
[
  {"type": "entity_property", "subject_param": "order_id", "property": "status",
   "operator": "==", "value": "pending"}
]
```

- `entity_property`：实体（由参数 `subject_param` 指到 node_key）的 extra_properties 里 `property` 与 `value` 满足 `operator`（`==`/`!=`/`>`/`>=`/`<`/`<=`/`in`/`contains`）。
- 多条校验取「与」，任一不通过即 `validation_failed`。

## 4. 执行方式（implementation）

| implementation | 语义 | 首版状态 |
| --- | --- | --- |
| `deterministic` | 内置确定性处理器（注册表），无 LLM | ✅ 落地 |
| `tool` | 调外部工具/HTTP 端点 | 预留（返回 `not_implemented`） |
| `llm` | 由大模型生成结果 | 预留 |
| `agent` | 子 Agent 流程 | 预留 |

**内置确定性处理器（首版注册表）**：

| 处理器 | 参数 | 行为 |
| --- | --- | --- |
| `SET_PROPERTY` | subject(entity_ref), predicate(string), object(string/number/boolean) | 写一条属性事实（复用 `write_fact`） |
| `LINK_ENTITIES` | subject(entity_ref), relation(string), object(entity_ref) | 写一条关系事实 |
| `ECHO` | message(string) | 原样返回（调试） |

## 5. 生命周期与治理

- Action 同其它本体对象走**草稿/确认**（draft/confirm）；确认后业务/应用才能调用。
- 每次执行写 `action_runs`（谁、何时、参数、结果、耗时、错误），带 PROV-O 溯源（`wasGeneratedBy=action:<name>`，`wasAttributedTo=执行者`）。
- 可选：执行记成**决策对象**（决策智能），连因果链。

## 6. 执行流程

```
resolve action(confirmed) → 校验参数(类型/必填/entity_ref 解析) → 跑 validations
  → 不通过: validation_failed
  → 通过: 执行 handler → 写 action_runs + provenance → 返回 output
```

- 参数错误：400；校验失败：返回 `{"status":"validation_failed","violations":[...]}`（HTTP 200，不抛错）。
- 处理器异常：`status=error` + error 消息。

## 7. API

```
GET/POST/PATCH/DELETE /api/ontology/action-types            # 草稿 CRUD
POST /api/ontology/confirm                                  # 复用既有确认（action_types 一并提升）
POST /api/ontology/action-types/{name}/execute              # 执行（走校验）
GET  /api/action-runs?action_id=&status=                     # 执行历史
GET  /api/action-runs/{id}                                  # 单次执行（含溯源）
```

## 8. 与 Agent 的关系

- 应用（`apps`）的**工具集 = 本体已确认的 Action Types**；Agent 的「工具调用」= 选择并执行某 Action。
- 确定性 action 无 LLM；`llm` action 的输出经校验与溯源。

## 9. 落地路线

1. `action_types` + `action_runs` 表 + 迁移。
2. 领域服务：CRUD + 草稿/确认 + 执行（内置处理器 + 校验）。
3. API + 前端「动作工作台」（定义参数/校验、执行、看运行历史）。
4. 溯源 + 决策集成。

## 10. 非目标（首版）

- 不做 `tool`/`llm`/`agent` 三种实现方式（只留桩）；不做字段级编辑权限/二次批准；不做动作的分布式调度/重试队列。
