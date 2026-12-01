"""SHACL 式约束校验（P1）：写实体/事实时对已确认本体做运行时校验。

两条约束来源都来自已确认本体：
- **字段约束**：实体类型 `extra_fields` 声明的字段名 + value_type，实体 `extra_properties`
  与属性事实的取值必须匹配。
- **组合约束**：`term_type_relation_allowlist` 声明的 (主体类型, 关系, 客体类型) 组合，
  关系事实必须命中；只有该关系被声明过约束时才收紧，没声明则放开。

规则：关系类型优先于字段名（同名时按关系解释）。全部失败即抛 `ConstraintViolation`，
不静默放行。
"""

from __future__ import annotations

import aiosqlite

from ontic.domain.ontology import (
    ValidationError,
    list_constraints,
    list_relation_types,
    list_term_types,
)


class ConstraintViolation(ValidationError):
    """事实/实体违反已确认本体的约束。"""


def check_value_type(value, value_type: str) -> bool:
    """判断一个具体值是否符合声明的 value_type。bool 永远不当作数值。"""
    if value_type == "string":
        return isinstance(value, str)
    if value_type == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if value_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if value_type == "number[]":
        return isinstance(value, list) and all(
            isinstance(v, (int, float)) and not isinstance(v, bool) for v in value
        )
    return False


async def _confirmed_term_type(conn: aiosqlite.Connection, tenant_id: str, value: str):
    for t in await list_term_types(conn, tenant_id, status="confirmed"):
        if t.value == value:
            return t
    return None


async def _term_type_of(conn: aiosqlite.Connection, tenant_id: str, node_key: str) -> str | None:
    cur = await conn.execute(
        "SELECT term_type FROM terms WHERE tenant_id = ? AND node_key = ?", (tenant_id, node_key)
    )
    r = await cur.fetchone()
    return r["term_type"] if r else None


async def validate_term_properties(
    conn: aiosqlite.Connection, tenant_id: str, term_type_value: str, extra_properties: dict
) -> None:
    """实体 extra_properties 必须落在已确认实体类型的字段声明内，且值类型匹配。"""
    term_type = await _confirmed_term_type(conn, tenant_id, term_type_value)
    if term_type is None:
        return  # 实体类型是否已确认由调用方（upsert_term）先保证
    for name, value in extra_properties.items():
        if name not in term_type.extra_fields:
            raise ConstraintViolation(
                f"字段 {name!r} 未在实体类型 {term_type.value!r} 中声明"
            )
        declared = term_type.extra_fields[name]
        if not check_value_type(value, declared):
            raise ConstraintViolation(
                f"字段 {name!r} 的值 {value!r} 不是声明的类型 {declared!r}"
            )


async def validate_fact(
    conn: aiosqlite.Connection,
    tenant_id: str,
    subject: str,
    predicate: str,
    object_value,
) -> None:
    """写事实前的约束校验：谓词必须是已确认关系类型（对象是实体）或已声明字段（对象是字面量）。"""
    subject_type = await _term_type_of(conn, tenant_id, subject)
    if subject_type is None:
        raise ConstraintViolation(f"事实主体 {subject!r} 不存在")

    relation_names = {
        r.relation_type for r in await list_relation_types(conn, tenant_id, status="confirmed")
    }
    if predicate in relation_names:
        await _validate_relation_fact(
            conn, tenant_id, subject_type, predicate, object_value
        )
        return

    term_type = await _confirmed_term_type(conn, tenant_id, subject_type)
    if term_type is not None and predicate in term_type.extra_fields:
        declared = term_type.extra_fields[predicate]
        if not check_value_type(object_value, declared):
            raise ConstraintViolation(
                f"属性 {predicate!r} 的值 {object_value!r} 不是声明的类型 {declared!r}"
            )
        return

    raise ConstraintViolation(
        f"谓词 {predicate!r} 既不是已确认关系类型，也不是实体类型 {subject_type!r} 的已声明字段"
    )


async def _validate_relation_fact(
    conn: aiosqlite.Connection,
    tenant_id: str,
    subject_type: str,
    predicate: str,
    object_value,
) -> None:
    if not isinstance(object_value, str):
        raise ConstraintViolation(f"关系 {predicate!r} 的 object 必须是实体 node_key（字符串）")
    object_type = await _term_type_of(conn, tenant_id, object_value)
    if object_type is None:
        raise ConstraintViolation(f"关系 {predicate!r} 的客体 {object_value!r} 不存在")

    constraints = await list_constraints(conn, tenant_id, status="confirmed")
    allowed = {
        c.object_term_type
        for c in constraints
        if c.subject_term_type == subject_type and c.relation_type == predicate
    }
    if allowed and object_type not in allowed:
        raise ConstraintViolation(
            f"组合不允许：{subject_type} -[{predicate}]-> {object_type}，"
            f"允许的客体类型: {sorted(allowed)}"
        )
