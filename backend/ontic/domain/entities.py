"""实体（Term）与双时态事实：模型 + CRUD。

核心不变量（继承 customer_rag 的 ADR-0003）：
- `node_key` 是身份键（SQLite 主键 + 图 MERGE 键），创建后永不改变。
- `standard_name` 只是展示名，可随时改名、不触发特殊处理、不使关系断链。
- 每条属性/关系都是双时态事实：valid_time（现实里何时为真）+ tx_time（系统何时记录）。
- 业务数据只引用**已确认**的本体：term_type 必须是 ontology_term_types 的 confirmed 行。

事实的 `object` 以 JSON 文本落库，保留 str/int/float 的类型边界（推理与 SHACL 校验靠它）。
"""

from __future__ import annotations

import enum
import json
import re
import uuid
from datetime import UTC, datetime

import aiosqlite
from pydantic import BaseModel, Field

from ontic.domain import validation
from ontic.domain.ontology import list_term_types


def new_id() -> str:
    return uuid.uuid4().hex


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _loads(text: str | None, default):
    if text is None:
        return default
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return default


# node_key：身份键，创建后不变。允许中文/字母数字/下划线/连字符，禁止空白与控制字符。
_NODE_KEY_PATTERN = re.compile(r"^[^\s\x00-\x1f]{1,256}$")


class TermSource(enum.StrEnum):
    manual = "manual"
    etl = "etl"
    review = "review"
    unknown = "unknown"


class Term(BaseModel):
    tenant_id: str
    node_key: str = ""  # 空则按 standard_name 生成
    standard_name: str
    term_type: str
    source: TermSource = TermSource.unknown  # 只在创建时写入，之后不改
    extra_properties: dict = Field(default_factory=dict)
    created_at: str | None = None  # 创建时间（只读，由落库时写入）
    provenance_id: str | None = None  # 指向 provenance 记录


class Fact(BaseModel):
    """一条双时态事实：实体属性或关系。

    `valid_from`/`valid_to` 是现实时间；`recorded_at` 是事务时间。二者分开，才能回答
    「截至 2026-06-01，这条 SKU 的价格是多少」这类审计查询。
    """

    id: str = Field(default_factory=new_id)
    tenant_id: str
    subject: str  # node_key
    predicate: str  # 关系类型或属性名
    object: str | int | float | None
    valid_from: datetime | None = None
    valid_to: datetime | None = None
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    provenance_id: str | None = None  # 指向 provenance 记录
    derived: bool = False  # 推理物化标记（derived=1 由推理引擎写入）


class UnknownTermTypeError(ValueError):
    """term_type 不是已确认的实体类型——业务数据不能引用未确认 schema。"""


def _normalize_node_key(term: Term) -> str:
    if term.node_key:
        return term.node_key
    return term.standard_name


async def require_confirmed_term_type(
    conn: aiosqlite.Connection, tenant_id: str, term_type: str
) -> None:
    """业务数据只能引用已确认的实体类型。"""
    for t in await list_term_types(conn, tenant_id, status="confirmed"):
        if t.value == term_type:
            return
    raise UnknownTermTypeError(
        f"实体类型 {term_type!r} 未确认或不存在，无法写入实体（租户 {tenant_id}）"
    )


async def upsert_term(conn: aiosqlite.Connection, term: Term) -> str:
    """按 node_key 幂等 upsert。返回最终落库的 node_key。

    `source` 只在首次创建时写入（已存在则不覆盖）；`standard_name`/`extra_properties`
    可随时更新，不改变身份键。
    """
    node_key = _normalize_node_key(term)
    if not _NODE_KEY_PATTERN.fullmatch(node_key):
        raise ValueError(f"非法 node_key: {node_key!r}")
    await require_confirmed_term_type(conn, term.tenant_id, term.term_type)
    await validation.validate_term_properties(
        conn, term.tenant_id, term.term_type, term.extra_properties
    )
    # 溯源优先：未显式指定 provenance_id 时自动落一条，实体也能指回「为什么」。
    if term.provenance_id is None:
        from ontic.provenance.model import ProvenanceKind

        term.provenance_id = new_id()
        await conn.execute(
            "INSERT INTO provenance "
            "(id, tenant_id, kind, attributed_to, generated_by, "
            "derived_from, informed_by, recorded_at) "
            "VALUES (?, ?, ?, NULL, ?, '[]', '[]', ?)",
            (
                term.provenance_id,
                term.tenant_id,
                ProvenanceKind.system.value,
                "domain:upsert_term",
                now_iso(),
            ),
        )
    await conn.execute(
        """
        INSERT INTO terms
            (tenant_id, node_key, standard_name, term_type, source, extra_properties,
             provenance_id, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(tenant_id, node_key) DO UPDATE SET
            standard_name = excluded.standard_name,
            term_type = excluded.term_type,
            extra_properties = excluded.extra_properties,
            provenance_id = excluded.provenance_id
        """,
        (
            term.tenant_id,
            node_key,
            term.standard_name,
            term.term_type,
            term.source.value,
            _dumps(term.extra_properties),
            term.provenance_id,
            now_iso(),
        ),
    )
    await conn.commit()
    # 写通镜像：内存图后端随写同步，知识浏览器无需重启即可见（seed 脚本是独立进程，
    # 仍需重启；应用内的 API/ETL/抽取/Action 写操作走这里都会实时进图）。
    from ontic.graph import get_graph_backend

    await get_graph_backend().upsert_term(term.model_copy(update={"node_key": node_key}))
    return node_key


async def list_terms(
    conn: aiosqlite.Connection, tenant_id: str, term_type: str | None = None,
    limit: int | None = None, offset: int = 0,
) -> list[Term]:
    query = "SELECT * FROM terms WHERE tenant_id = ?"
    params: list = [tenant_id]
    if term_type is not None:
        query += " AND term_type = ?"
        params.append(term_type)
    query += " ORDER BY node_key"
    if limit is not None:
        query += " LIMIT ? OFFSET ?"
        params.extend([limit, offset])
    rows = await conn.execute_fetchall(query, params)
    return [
        Term(
            tenant_id=r["tenant_id"],
            node_key=r["node_key"],
            standard_name=r["standard_name"],
            term_type=r["term_type"],
            source=r["source"],
            extra_properties=_loads(r["extra_properties"], {}),
            created_at=r["created_at"],
            provenance_id=r["provenance_id"] if "provenance_id" in r.keys() else None,
        )
        for r in rows
    ]


async def get_term(
    conn: aiosqlite.Connection, tenant_id: str, node_key: str
) -> Term | None:
    cursor = await conn.execute(
        "SELECT * FROM terms WHERE tenant_id = ? AND node_key = ?", (tenant_id, node_key)
    )
    r = await cursor.fetchone()
    if r is None:
        return None
    return Term(
        tenant_id=r["tenant_id"],
        node_key=r["node_key"],
        standard_name=r["standard_name"],
        term_type=r["term_type"],
        source=r["source"],
        extra_properties=_loads(r["extra_properties"], {}),
        created_at=r["created_at"],
        provenance_id=r["provenance_id"] if "provenance_id" in r.keys() else None,
    )


async def write_fact(conn: aiosqlite.Connection, fact: Fact) -> str:
    """写一条双时态事实。`object` 以 JSON 落库保留类型边界。返回 fact id。"""
    if fact.id is None:
        fact.id = new_id()
    # 关系/属性必须通过已确认本体的运行时约束（组合约束 + 字段约束）。
    await validation.validate_fact(
        conn, fact.tenant_id, fact.subject, fact.predicate, fact.object
    )
    # 溯源优先：调用方未显式指定 provenance_id 时，自动落一条 provenance，保证「每条事实
    # 都有为什么」的不变量（seed/动作/推理等非 API 写路径也一视同仁）。
    if fact.provenance_id is None:
        from ontic.provenance.model import ProvenanceKind

        fact.provenance_id = new_id()
        kind = ProvenanceKind.reasoning.value if fact.derived else ProvenanceKind.system.value
        await conn.execute(
            "INSERT INTO provenance "
            "(id, tenant_id, kind, attributed_to, generated_by, "
            "derived_from, informed_by, recorded_at) "
            "VALUES (?, ?, ?, NULL, ?, '[]', '[]', ?)",
            (
                fact.provenance_id,
                fact.tenant_id,
                kind,
                "domain:write_fact",
                fact.recorded_at.isoformat(),
            ),
        )
    await conn.execute(
        """
        INSERT INTO facts
            (id, tenant_id, subject, predicate, object, object_text, valid_from, valid_to,
             recorded_at, provenance_id, derived)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            fact.id,
            fact.tenant_id,
            fact.subject,
            fact.predicate,
            _dumps(fact.object),
            fact.object if isinstance(fact.object, str) else None,
            fact.valid_from.isoformat() if fact.valid_from else None,
            fact.valid_to.isoformat() if fact.valid_to else None,
            fact.recorded_at.isoformat(),
            fact.provenance_id,
            int(fact.derived),
        ),
    )
    await conn.commit()
    # 写通镜像：事实同步进图后端（关系事实物化为边，属性事实物化为节点属性）。
    from ontic.graph import get_graph_backend

    await get_graph_backend().write_fact(fact)
    return fact.id


async def list_facts(
    conn: aiosqlite.Connection, tenant_id: str, subject: str | None = None,
    limit: int | None = None, offset: int = 0,
) -> list[Fact]:
    query = "SELECT * FROM facts WHERE tenant_id = ?"
    params: list = [tenant_id]
    if subject is not None:
        query += " AND subject = ?"
        params.append(subject)
    query += " ORDER BY recorded_at"
    if limit is not None:
        query += " LIMIT ? OFFSET ?"
        params.extend([limit, offset])
    rows = await conn.execute_fetchall(query, params)
    return [_row_to_fact(r) for r in rows]


def _row_to_fact(r: aiosqlite.Row) -> Fact:
    return Fact(
        id=r["id"],
        tenant_id=r["tenant_id"],
        subject=r["subject"],
        predicate=r["predicate"],
        object=_loads(r["object"], None),
        valid_from=datetime.fromisoformat(r["valid_from"]) if r["valid_from"] else None,
        valid_to=datetime.fromisoformat(r["valid_to"]) if r["valid_to"] else None,
        recorded_at=datetime.fromisoformat(r["recorded_at"]),
        provenance_id=r["provenance_id"],
        derived=bool(r["derived"]),
    )
