"""本体 schema 三类对象 + 词汇表：模型、校验、CRUD。

- 实体类型 / 关系类型 / 约束 走草稿-确认两态，业务数据只能引用已确认版本。
- 词汇表是常驻查找表，不参与草稿/确认。

写操作一律写进 `draft`；`confirm` 见 `ontology_lifecycle.py`。
"""

from __future__ import annotations

import enum
import json
import re
from datetime import UTC, datetime

import aiosqlite
from pydantic import BaseModel, Field

# 字段值类型白名单。拒绝 Python bool（bool 是 int 子类，混入数值类型会被静默接受）。
VALUE_TYPES = {"string", "number", "integer", "number[]"}

# 关系类型命名约束。中文业务名放 example_phrase，不放关系名。
RELATION_TYPE_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")

# 实体类型名约束：非空、无控制字符、不超长。
TERM_TYPE_PATTERN = re.compile(r"^[^\x00-\x1f]{1,128}$")

# 字段名约束（extra_fields 的 key）。收口成标识符：将来会落 Cypher 属性/SHACL 路径。
EXTRA_FIELD_NAME_PATTERN = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _loads(text: str, default):
    try:
        return json.loads(text) if text else default
    except json.JSONDecodeError:
        return default


class LifecycleStatus(enum.StrEnum):
    draft = "draft"
    confirmed = "confirmed"


class TermType(BaseModel):
    """实体类型（ontology_term_types）。"""

    tenant_id: str
    value: str
    status: LifecycleStatus = LifecycleStatus.draft
    extra_fields: dict[str, str] = Field(default_factory=dict)  # 字段名 -> value_type
    node_key_template: str | None = None
    description: str | None = None


class RelationType(BaseModel):
    """关系类型（tenant_relation_types）。"""

    tenant_id: str
    relation_type: str
    status: LifecycleStatus = LifecycleStatus.draft
    example_phrase: str | None = None


class Constraint(BaseModel):
    """约束（term_type_relation_allowlist）——允许组合。"""

    tenant_id: str
    subject_term_type: str
    relation_type: str
    object_term_type: str
    status: LifecycleStatus = LifecycleStatus.draft


class VocabularyEntry(BaseModel):
    """词汇表条目——SKOS 式 altLabel / broader / definition。"""

    tenant_id: str
    concept: str
    alt_labels: list[str] = Field(default_factory=list)
    broader: str | None = None
    definition: str | None = None


# ---- 校验 ----

class ValidationError(ValueError):
    """本体 schema 校验失败。"""


def validate_value_type(value_type: str) -> None:
    if value_type not in VALUE_TYPES:
        raise ValidationError(f"非法 value_type: {value_type!r}，允许 {sorted(VALUE_TYPES)}")


def validate_term_type_value(value: str) -> None:
    if not TERM_TYPE_PATTERN.fullmatch(value or ""):
        raise ValidationError(f"非法实体类型名: {value!r}")


def validate_relation_type(relation_type: str) -> None:
    if not RELATION_TYPE_PATTERN.fullmatch(relation_type or ""):
        raise ValidationError(
            f"非法关系类型名: {relation_type!r}，需匹配 ^[A-Z][A-Z0-9_]{{0,63}}$"
        )


def validate_term_type_spec(term_type: TermType) -> None:
    validate_term_type_value(term_type.value)
    for name, value_type in term_type.extra_fields.items():
        if not EXTRA_FIELD_NAME_PATTERN.fullmatch(name):
            raise ValidationError(
                f"非法字段名: {name!r}，需匹配 ^[a-zA-Z_][a-zA-Z0-9_]{{0,63}}$"
            )
        validate_value_type(value_type)


# ---- 实体类型 CRUD ----

async def list_term_types(
    conn: aiosqlite.Connection, tenant_id: str, status: str | None = None
) -> list[TermType]:
    if status is None:
        rows = await conn.execute_fetchall(
            "SELECT * FROM ontology_term_types WHERE tenant_id = ? ORDER BY value",
            (tenant_id,),
        )
    else:
        rows = await conn.execute_fetchall(
            "SELECT * FROM ontology_term_types WHERE tenant_id = ? AND status = ? ORDER BY value",
            (tenant_id, status),
        )
    return [
        TermType(
            tenant_id=r["tenant_id"],
            value=r["value"],
            status=r["status"],
            extra_fields=_loads(r["extra_fields"], {}),
            node_key_template=r["node_key_template"],
            description=r["description"],
        )
        for r in rows
    ]


async def create_term_type(conn: aiosqlite.Connection, term_type: TermType) -> None:
    validate_term_type_spec(term_type)
    await conn.execute(
        """
        INSERT INTO ontology_term_types
            (tenant_id, value, status, extra_fields, node_key_template, description, updated_at)
        VALUES (?, ?, 'draft', ?, ?, ?, ?)
        ON CONFLICT(tenant_id, value, status) DO UPDATE SET
            extra_fields = excluded.extra_fields,
            node_key_template = excluded.node_key_template,
            description = excluded.description,
            updated_at = excluded.updated_at
        """,
        (
            term_type.tenant_id,
            term_type.value,
            _dumps(term_type.extra_fields),
            term_type.node_key_template,
            term_type.description,
            now_iso(),
        ),
    )
    await conn.commit()


async def delete_term_type(conn: aiosqlite.Connection, tenant_id: str, value: str) -> None:
    """只删草稿行；已确认的实体类型要通过「编辑草稿 → confirm」下线，不能直接删。"""
    await conn.execute(
        "DELETE FROM ontology_term_types WHERE tenant_id = ? AND value = ? AND status = 'draft'",
        (tenant_id, value),
    )
    await conn.commit()


# ---- 关系类型 CRUD ----

async def list_relation_types(
    conn: aiosqlite.Connection, tenant_id: str, status: str | None = None
) -> list[RelationType]:
    if status is None:
        rows = await conn.execute_fetchall(
            "SELECT * FROM tenant_relation_types WHERE tenant_id = ? ORDER BY relation_type",
            (tenant_id,),
        )
    else:
        rows = await conn.execute_fetchall(
            "SELECT * FROM tenant_relation_types WHERE tenant_id = ? AND status = ? "
            "ORDER BY relation_type",
            (tenant_id, status),
        )
    return [
        RelationType(
            tenant_id=r["tenant_id"],
            relation_type=r["relation_type"],
            status=r["status"],
            example_phrase=r["example_phrase"],
        )
        for r in rows
    ]


async def create_relation_type(conn: aiosqlite.Connection, rel: RelationType) -> None:
    validate_relation_type(rel.relation_type)
    await conn.execute(
        """
        INSERT INTO tenant_relation_types
            (tenant_id, relation_type, status, example_phrase, updated_at)
        VALUES (?, ?, 'draft', ?, ?)
        ON CONFLICT(tenant_id, relation_type, status) DO UPDATE SET
            example_phrase = excluded.example_phrase,
            updated_at = excluded.updated_at
        """,
        (rel.tenant_id, rel.relation_type, rel.example_phrase, now_iso()),
    )
    await conn.commit()


async def delete_relation_type(
    conn: aiosqlite.Connection, tenant_id: str, relation_type: str
) -> None:
    await conn.execute(
        "DELETE FROM tenant_relation_types WHERE tenant_id = ? AND relation_type = ? "
        "AND status = 'draft'",
        (tenant_id, relation_type),
    )
    await conn.commit()


# ---- 约束 CRUD ----

async def list_constraints(
    conn: aiosqlite.Connection, tenant_id: str, status: str | None = None
) -> list[Constraint]:
    if status is None:
        rows = await conn.execute_fetchall(
            "SELECT * FROM term_type_relation_allowlist WHERE tenant_id = ? "
            "ORDER BY subject_term_type, relation_type, object_term_type",
            (tenant_id,),
        )
    else:
        rows = await conn.execute_fetchall(
            "SELECT * FROM term_type_relation_allowlist WHERE tenant_id = ? AND status = ? "
            "ORDER BY subject_term_type, relation_type, object_term_type",
            (tenant_id, status),
        )
    return [
        Constraint(
            tenant_id=r["tenant_id"],
            subject_term_type=r["subject_term_type"],
            relation_type=r["relation_type"],
            object_term_type=r["object_term_type"],
            status=r["status"],
        )
        for r in rows
    ]


async def create_constraint(conn: aiosqlite.Connection, c: Constraint) -> None:
    validate_relation_type(c.relation_type)
    await conn.execute(
        """
        INSERT INTO term_type_relation_allowlist
            (tenant_id, subject_term_type, relation_type, object_term_type, status)
        VALUES (?, ?, ?, ?, 'draft')
        ON CONFLICT(tenant_id, subject_term_type, relation_type, object_term_type, status)
        DO NOTHING
        """,
        (c.tenant_id, c.subject_term_type, c.relation_type, c.object_term_type),
    )
    await conn.commit()


async def delete_constraint(
    conn: aiosqlite.Connection,
    tenant_id: str,
    subject_term_type: str,
    relation_type: str,
    object_term_type: str,
) -> None:
    await conn.execute(
        "DELETE FROM term_type_relation_allowlist "
        "WHERE tenant_id = ? AND subject_term_type = ? AND relation_type = ? "
        "AND object_term_type = ? AND status = 'draft'",
        (tenant_id, subject_term_type, relation_type, object_term_type),
    )
    await conn.commit()


# ---- 词汇表 CRUD ----

async def list_vocabulary(conn: aiosqlite.Connection, tenant_id: str) -> list[VocabularyEntry]:
    rows = await conn.execute_fetchall(
        "SELECT * FROM vocabulary WHERE tenant_id = ? ORDER BY concept", (tenant_id,)
    )
    return [
        VocabularyEntry(
            tenant_id=r["tenant_id"],
            concept=r["concept"],
            alt_labels=_loads(r["alt_labels"], []),
            broader=r["broader"],
            definition=r["definition"],
        )
        for r in rows
    ]


async def upsert_vocabulary(conn: aiosqlite.Connection, entry: VocabularyEntry) -> None:
    await conn.execute(
        """
        INSERT INTO vocabulary (tenant_id, concept, alt_labels, broader, definition)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(tenant_id, concept) DO UPDATE SET
            alt_labels = excluded.alt_labels,
            broader = excluded.broader,
            definition = excluded.definition
        """,
        (
            entry.tenant_id,
            entry.concept,
            _dumps(entry.alt_labels),
            entry.broader,
            entry.definition,
        ),
    )
    await conn.commit()


async def delete_vocabulary(conn: aiosqlite.Connection, tenant_id: str, concept: str) -> None:
    await conn.execute(
        "DELETE FROM vocabulary WHERE tenant_id = ? AND concept = ?", (tenant_id, concept)
    )
    await conn.commit()
