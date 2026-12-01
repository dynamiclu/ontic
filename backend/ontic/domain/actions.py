"""动作（Action）：一等可执行本体对象（Palantir 风格）。

Action Type = 定义「能做什么、需要什么参数、返回什么、执行前要满足什么约束」。
- 走草稿/确认生命周期（并入 ontology confirm）。
- 每次执行写 `action_runs`（谁、何时、参数、结果、耗时、错误），带 PROV-O 溯源。
- 首版只实现 deterministic 内置处理器（SET_PROPERTY / LINK_ENTITIES / ECHO）；
  tool / llm / agent 为预留桩。
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime
from typing import Any

import aiosqlite
from pydantic import BaseModel, Field

from ontic.domain.entities import Fact, Term, get_term, upsert_term, write_fact
from ontic.domain.ontology import ValidationError

NAME_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
VALUE_TYPES = {"string", "number", "integer", "boolean", "entity_ref"}
IMPLEMENTATIONS = {"deterministic", "tool", "llm", "agent"}
OPERATORS = {"==", "!=", ">", ">=", "<", "<=", "in", "contains"}


def new_id() -> str:
    return uuid.uuid4().hex


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _loads(text, default):
    try:
        return json.loads(text) if text else default
    except (json.JSONDecodeError, TypeError):
        return default


class ActionParameter(BaseModel):
    name: str
    value_type: str = "string"
    required: bool = True
    default: Any = None


class ActionValidation(BaseModel):
    type: str = "entity_property"
    subject_param: str
    property: str
    operator: str = "=="
    value: Any = None


class ActionType(BaseModel):
    tenant_id: str
    name: str
    status: str = "draft"
    description: str = ""
    parameters: list[ActionParameter] = Field(default_factory=list)
    result_type: str = "none"
    implementation: str = "deterministic"
    validations: list[ActionValidation] = Field(default_factory=list)


def _validate_spec(action: ActionType) -> None:
    if not NAME_PATTERN.fullmatch(action.name or ""):
        raise ValidationError(f"非法动作名: {action.name!r}，需匹配 ^[A-Z][A-Z0-9_]{{0,63}}$")
    if action.implementation not in IMPLEMENTATIONS:
        raise ValidationError(
            f"非法 implementation: {action.implementation!r}，可选 {sorted(IMPLEMENTATIONS)}"
        )
    for p in action.parameters:
        if p.value_type not in VALUE_TYPES:
            raise ValidationError(f"非法参数类型 {p.value_type!r}，可选 {sorted(VALUE_TYPES)}")
    for v in action.validations:
        if v.operator not in OPERATORS:
            raise ValidationError(f"非法校验操作符 {v.operator!r}，可选 {sorted(OPERATORS)}")


def _row_to_action(r: aiosqlite.Row) -> ActionType:
    return ActionType(
        tenant_id=r["tenant_id"],
        name=r["name"],
        status=r["status"],
        description=r["description"],
        parameters=[ActionParameter(**p) for p in _loads(r["parameters"], [])],
        result_type=r["result_type"],
        implementation=r["implementation"],
        validations=[ActionValidation(**v) for v in _loads(r["validations"], [])],
    )


# ---- CRUD ----

async def list_action_types(
    conn: aiosqlite.Connection, tenant_id: str, status: str | None = None
) -> list[ActionType]:
    if status is None:
        rows = await conn.execute_fetchall(
            "SELECT * FROM action_types WHERE tenant_id = ? ORDER BY name", (tenant_id,)
        )
    else:
        rows = await conn.execute_fetchall(
            "SELECT * FROM action_types WHERE tenant_id = ? AND status = ? ORDER BY name",
            (tenant_id, status),
        )
    return [_row_to_action(r) for r in rows]


async def create_action_type(conn: aiosqlite.Connection, action: ActionType) -> None:
    _validate_spec(action)
    await conn.execute(
        """
        INSERT INTO action_types
            (tenant_id, name, status, description, parameters, result_type,
             implementation, validations, created_at, updated_at)
        VALUES (?, ?, 'draft', ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(tenant_id, name, status) DO UPDATE SET
            description = excluded.description,
            parameters = excluded.parameters,
            result_type = excluded.result_type,
            implementation = excluded.implementation,
            validations = excluded.validations,
            updated_at = excluded.updated_at
        """,
        (
            action.tenant_id,
            action.name,
            action.description,
            _dumps([p.model_dump() for p in action.parameters]),
            action.result_type,
            action.implementation,
            _dumps([v.model_dump() for v in action.validations]),
            _now_iso(),
            _now_iso(),
        ),
    )
    await conn.commit()


async def delete_action_type(conn: aiosqlite.Connection, tenant_id: str, name: str) -> None:
    """只删草稿；已确认动作通过「编辑草稿 → confirm」下线。"""
    await conn.execute(
        "DELETE FROM action_types WHERE tenant_id = ? AND name = ? AND status = 'draft'",
        (tenant_id, name),
    )
    await conn.commit()


async def get_confirmed_action(
    conn: aiosqlite.Connection, tenant_id: str, name: str
) -> ActionType | None:
    cursor = await conn.execute(
        "SELECT * FROM action_types WHERE tenant_id = ? AND name = ? AND status = 'confirmed'",
        (tenant_id, name),
    )
    r = await cursor.fetchone()
    return _row_to_action(r) if r else None


# ---- 校验与执行 ----

def _check(actual, operator: str, expected) -> bool:
    if operator == "==":
        return actual == expected
    if operator == "!=":
        return actual != expected
    if operator == ">":
        return actual > expected
    if operator == ">=":
        return actual >= expected
    if operator == "<":
        return actual < expected
    if operator == "<=":
        return actual <= expected
    if operator == "in":
        return actual in expected
    if operator == "contains":
        return expected in actual
    raise ValidationError(f"未知操作符 {operator!r}")


async def _validate_params(
    conn: aiosqlite.Connection, tenant_id: str, action: ActionType, input: dict
) -> dict:
    out = dict(input)
    for p in action.parameters:
        if p.name not in out or out[p.name] is None:
            if p.required:
                raise ValidationError(f"缺少必填参数 {p.name!r}")
            if p.default is not None:
                out[p.name] = p.default
            continue
        value = out[p.name]
        if p.value_type == "entity_ref":
            if not isinstance(value, str):
                raise ValidationError(f"参数 {p.name!r} 应为实体 node_key（字符串）")
            if await get_term(conn, tenant_id, value) is None:
                raise ValidationError(f"参数 {p.name!r} 引用的实体 {value!r} 不存在")
        elif p.value_type == "string":
            if not isinstance(value, str):
                raise ValidationError(f"参数 {p.name!r} 应为字符串")
        elif p.value_type == "number":
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise ValidationError(f"参数 {p.name!r} 应为数值")
        elif p.value_type == "integer":
            if not isinstance(value, int) or isinstance(value, bool):
                raise ValidationError(f"参数 {p.name!r} 应为整数")
        elif p.value_type == "boolean":
            if not isinstance(value, bool):
                raise ValidationError(f"参数 {p.name!r} 应为布尔")
    return out


async def _run_validations(
    conn: aiosqlite.Connection, tenant_id: str, action: ActionType, input: dict
) -> list[str]:
    violations: list[str] = []
    for v in action.validations:
        if v.type == "entity_property":
            subject_key = input.get(v.subject_param)
            term = (
                await get_term(conn, tenant_id, subject_key)
                if isinstance(subject_key, str)
                else None
            )
            if term is None:
                violations.append(f"校验主体 {subject_key!r} 不存在")
                continue
            actual = term.extra_properties.get(v.property)
            if not _check(actual, v.operator, v.value):
                violations.append(
                    f"{v.property} {v.operator} {v.value!r} 不满足（当前 {actual!r}）"
                )
        else:
            violations.append(f"未知校验类型 {v.type!r}")
    return violations


async def _handler_set_property(conn, tenant_id, input) -> dict:
    fact = Fact(
        tenant_id=tenant_id, subject=input["subject"], predicate=input["predicate"],
        object=input["object"],
    )
    await write_fact(conn, fact)
    return {"fact_id": fact.id}


async def _handler_link_entities(conn, tenant_id, input) -> dict:
    fact = Fact(
        tenant_id=tenant_id, subject=input["subject"], predicate=input["relation"],
        object=input["object"],
    )
    await write_fact(conn, fact)
    return {"fact_id": fact.id}


async def _handler_echo(conn, tenant_id, input) -> dict:
    return {"echo": input.get("message", "")}


async def _handler_set_order_status(conn, tenant_id, input) -> dict:
    """订单状态流转：写 order.status 事实，并同步更新实体的当前状态快照。"""
    order_id = input["order_id"]
    status = input["status"]
    fact = Fact(
        tenant_id=tenant_id, subject=order_id, predicate="status", object=status,
    )
    await write_fact(conn, fact)
    # 保持「extra_properties = 当前快照」不变量，避免快照滞后于最新事实。
    term = await get_term(conn, tenant_id, order_id)
    if term is not None:
        await upsert_term(conn, Term(
            tenant_id=tenant_id, node_key=term.node_key, standard_name=term.standard_name,
            term_type=term.term_type, source=term.source,
            extra_properties={**term.extra_properties, "status": status},
        ))
    return {"fact_id": fact.id, "order_id": order_id, "status": status}


async def _handler_add_stock(conn, tenant_id, input) -> dict:
    """增加图书库存：写 stock 事实（历史），并同步更新实体快照（当前值）。"""
    book_id = input["book_id"]
    quantity = input["quantity"]
    term = await get_term(conn, tenant_id, book_id)
    if term is None:
        raise ValidationError(f"图书 {book_id!r} 不存在")
    current = term.extra_properties.get("stock", 0)
    new_stock = current + quantity
    await upsert_term(conn, Term(
        tenant_id=tenant_id, node_key=term.node_key, standard_name=term.standard_name,
        term_type=term.term_type, source=term.source,
        extra_properties={**term.extra_properties, "stock": new_stock},
    ))
    fact = Fact(
        tenant_id=tenant_id, subject=book_id, predicate="stock", object=new_stock,
    )
    await write_fact(conn, fact)
    return {"book_id": book_id, "stock": new_stock, "fact_id": fact.id}


async def _handler_rate_book(conn, tenant_id, input) -> dict:
    """用户评价图书：写 user REVIEWED book 关系事实。"""
    fact = Fact(
        tenant_id=tenant_id, subject=input["user_id"], predicate="REVIEWED",
        object=input["book_id"],
    )
    await write_fact(conn, fact)
    return {"fact_id": fact.id}


_DETERMINISTIC_HANDLERS = {
    "SET_PROPERTY": _handler_set_property,
    "LINK_ENTITIES": _handler_link_entities,
    "ECHO": _handler_echo,
    "SET_ORDER_STATUS": _handler_set_order_status,
    "ADD_STOCK": _handler_add_stock,
    "RATE_BOOK": _handler_rate_book,
}


async def execute_action(
    conn: aiosqlite.Connection, tenant_id: str, name: str, input: dict,
    *, app_id: str | None = None, session_id: str | None = None, account_id: str | None = None,
) -> dict:
    action = await get_confirmed_action(conn, tenant_id, name)
    if action is None:
        raise ValidationError(f"动作 {name!r} 未确认或不存在")

    input = await _validate_params(conn, tenant_id, action, input)
    violations = await _run_validations(conn, tenant_id, action, input)

    run_id = new_id()
    provenance_id = new_id()
    started = datetime.now(UTC)

    if violations:
        status, output, error = "validation_failed", None, None
    elif action.implementation != "deterministic":
        status, output, error = (
            "error", None,
            f"implementation {action.implementation!r} 未实现（首版仅 deterministic）",
        )
    else:
        handler = _DETERMINISTIC_HANDLERS.get(action.name)
        if handler is None:
            status, output, error = "error", None, f"无内置处理器 {action.name!r}"
        else:
            try:
                output = await handler(conn, tenant_id, input)
                status, error = "success", None
            except Exception as e:  # noqa: BLE001
                output, status, error = None, "error", str(e)

    finished = datetime.now(UTC)
    latency_ms = int((finished - started).total_seconds() * 1000)

    await conn.execute(
        """
        INSERT INTO provenance
            (id, tenant_id, kind, attributed_to, generated_by,
             derived_from, informed_by, recorded_at)
        VALUES (?, ?, ?, ?, ?, '[]', '[]', ?)
        """,
        (
            provenance_id, tenant_id, "action", account_id, f"action:{name}", _now_iso(),
        ),
    )
    await conn.execute(
        """
        INSERT INTO action_runs
            (id, tenant_id, action_name, app_id, session_id, account_id, input, output,
             status, error, latency_ms, provenance_id, started_at, finished_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id, tenant_id, name, app_id, session_id, account_id, _dumps(input),
            _dumps(output) if output is not None else None, status, error, latency_ms,
            provenance_id, started.isoformat(), finished.isoformat(),
        ),
    )
    await conn.commit()

    return {
        "run_id": run_id,
        "status": status,
        "output": output,
        "violations": violations,
        "error": error,
        "latency_ms": latency_ms,
        "provenance_id": provenance_id,
    }


# ---- 运行历史 ----

async def list_action_runs(
    conn: aiosqlite.Connection, tenant_id: str, action_name: str | None = None,
    status: str | None = None,
) -> list[dict]:
    query = "SELECT * FROM action_runs WHERE tenant_id = ?"
    params: list = [tenant_id]
    if action_name:
        query += " AND action_name = ?"
        params.append(action_name)
    if status:
        query += " AND status = ?"
        params.append(status)
    query += " ORDER BY started_at DESC LIMIT 200"
    rows = await conn.execute_fetchall(query, params)
    return [
        {
            "id": r["id"],
            "action_name": r["action_name"],
            "app_id": r["app_id"],
            "account_id": r["account_id"],
            "input": _loads(r["input"], {}),
            "output": _loads(r["output"], None),
            "status": r["status"],
            "error": r["error"],
            "latency_ms": r["latency_ms"],
            "provenance_id": r["provenance_id"],
            "started_at": r["started_at"],
            "finished_at": r["finished_at"],
        }
        for r in rows
    ]


async def get_action_run(conn: aiosqlite.Connection, tenant_id: str, run_id: str) -> dict | None:
    cursor = await conn.execute(
        "SELECT * FROM action_runs WHERE tenant_id = ? AND id = ?", (tenant_id, run_id)
    )
    r = await cursor.fetchone()
    if r is None:
        return None
    return {
        "id": r["id"],
        "action_name": r["action_name"],
        "input": _loads(r["input"], {}),
        "output": _loads(r["output"], None),
        "status": r["status"],
        "error": r["error"],
        "latency_ms": r["latency_ms"],
        "provenance_id": r["provenance_id"],
        "started_at": r["started_at"],
        "finished_at": r["finished_at"],
    }
