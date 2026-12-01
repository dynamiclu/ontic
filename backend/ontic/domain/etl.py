"""确定性 ETL：把 Excel/CSV 表按列映射确定性地导入成实体与关系。

正确性由映射保证，无 LLM、无幻觉；`source='etl'`，全程带 PROV-O 溯源。
- `run_etl` 先做**预检**（实体类型已确认、关系类型通过 allowlist），失败则不写任何行。
- 按 `node_key` 幂等 upsert（`source` 只在首次创建时写）。
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime

import aiosqlite
from pydantic import BaseModel, Field

from ontic.domain import entities as ent
from ontic.domain import ontology as ont
from ontic.domain.documents import get_document
from ontic.parsing import parse_table
from ontic.provenance import store as prov_store
from ontic.provenance.model import ProvenanceKind, ProvenanceRecord
from ontic.storage import get_storage


def new_id() -> str:
    return uuid.uuid4().hex


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


class EtlMapping(BaseModel):
    id: str = Field(default_factory=new_id)
    tenant_id: str
    document_id: str
    sheet: str | None = None
    # column_mappings: {term_type, standard_name_column, property_columns, relation_mappings}
    column_mappings: dict = Field(default_factory=dict)
    node_key_template: str | None = None
    created_at: str | None = None


async def save_mapping(conn: aiosqlite.Connection, mapping: EtlMapping) -> EtlMapping:
    mapping.created_at = now_iso()
    await conn.execute(
        """
        INSERT INTO etl_mappings (id, tenant_id, document_id, sheet, column_mappings,
                                  node_key_template, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            mapping.id, mapping.tenant_id, mapping.document_id, mapping.sheet,
            json.dumps(mapping.column_mappings, ensure_ascii=False),
            mapping.node_key_template, mapping.created_at,
        ),
    )
    await conn.commit()
    return mapping


async def get_mapping(
    conn: aiosqlite.Connection, tenant_id: str, mapping_id: str
) -> EtlMapping | None:
    cursor = await conn.execute(
        "SELECT * FROM etl_mappings WHERE id = ? AND tenant_id = ?", (mapping_id, tenant_id)
    )
    r = await cursor.fetchone()
    return _row_to_mapping(r) if r is not None else None


async def list_mappings(
    conn: aiosqlite.Connection, tenant_id: str, document_id: str | None = None
) -> list[EtlMapping]:
    if document_id:
        rows = await conn.execute_fetchall(
            "SELECT * FROM etl_mappings WHERE tenant_id = ? AND document_id = ?",
            (tenant_id, document_id),
        )
    else:
        rows = await conn.execute_fetchall(
            "SELECT * FROM etl_mappings WHERE tenant_id = ?", (tenant_id,)
        )
    return [_row_to_mapping(r) for r in rows]


def _row_to_mapping(r: aiosqlite.Row) -> EtlMapping:
    return EtlMapping(
        id=r["id"],
        tenant_id=r["tenant_id"],
        document_id=r["document_id"],
        sheet=r["sheet"],
        column_mappings=json.loads(r["column_mappings"] or "{}"),
        node_key_template=r["node_key_template"],
        created_at=r["created_at"],
    )


# --- 运行 ---


def _fill_template(template: str | None, row: dict[str, str]) -> str:
    if not template:
        return ""
    return re.sub(r"\{(\w+)\}", lambda m: str(row.get(m.group(1), "")), template)


def _coerce(value: str):
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else value
    text = str(value).strip()
    if text == "":
        return None
    try:
        return int(text)
    except ValueError:
        pass
    try:
        num = float(text)
        return int(num) if num.is_integer() else num
    except ValueError:
        pass
    return text


async def _load_table(doc, mapping: EtlMapping) -> tuple[list[str], list[dict[str, str]]]:
    storage = get_storage()
    data = await storage.read(doc.storage_key)
    rows = parse_table(data, doc.file_type, mapping.sheet)
    if not rows:
        return [], []
    header = [str(h).strip() for h in rows[0]]
    records: list[dict[str, str]] = []
    for cells in rows[1:]:
        row = {header[i]: cells[i] if i < len(cells) else "" for i in range(len(header))}
        if any(str(v).strip() for v in row.values()):
            records.append(row)
    return header, records


async def preview_etl(conn: aiosqlite.Connection, mapping: EtlMapping, limit: int = 5) -> dict:
    """预览映射结果：返回前 N 行将生成的实体/关系，不写库。"""
    doc = await get_document(conn, mapping.tenant_id, mapping.document_id)
    if doc is None:
        raise ValueError("文档不存在")
    _, records = await _load_table(doc, mapping)
    cm = mapping.column_mappings
    preview = []
    for row in records[:limit]:
        preview.append(_map_row(mapping, cm, row))
    return {"preview": preview, "total_rows": len(records)}


async def run_etl(conn: aiosqlite.Connection, mapping: EtlMapping) -> dict:
    """执行导入。返回统计。预检失败则抛错、不写任何行。"""
    doc = await get_document(conn, mapping.tenant_id, mapping.document_id)
    if doc is None:
        raise ValueError("文档不存在")
    cm = mapping.column_mappings
    term_type = cm.get("term_type")
    if not term_type:
        raise ValueError("column_mappings 缺少 term_type")

    # 预检：实体类型已确认。
    await ent.require_confirmed_term_type(conn, mapping.tenant_id, term_type)

    std_col = cm.get("standard_name_column")
    prop_cols = cm.get("property_columns") or {}
    rel_maps = cm.get("relation_mappings") or []

    # 预检：关系映射的 relation_type / object_term_type 也必须已确认，避免写图中途失败残留半成品。
    confirmed_relations = {
        r.relation_type
        for r in await ont.list_relation_types(conn, mapping.tenant_id, status="confirmed")
    }
    for rel in rel_maps:
        rel_type = rel.get("relation_type")
        if rel_type and rel_type not in confirmed_relations:
            raise ValueError(f"关系类型 {rel_type!r} 未确认，无法导入")
        obj_term_type = rel.get("object_term_type")
        if obj_term_type:
            await ent.require_confirmed_term_type(conn, mapping.tenant_id, obj_term_type)

    header, records = await _load_table(doc, mapping)
    if not records:
        return {"entities_created": 0, "facts_created": 0, "rows": 0}

    # 预检：表头必须含所需列。
    required = [c for c in [std_col, *prop_cols.values()] if c]
    missing = [c for c in required if c not in header]
    if missing:
        raise ValueError(f"表头缺少列: {', '.join(missing)}")

    entities_created = 0
    facts_created = 0
    for row in records:
        node_key = _fill_template(mapping.node_key_template, row)
        std_name = (row.get(std_col) if std_col else "") or node_key or ""
        if not std_name:
            continue
        if not node_key:
            node_key = std_name

        extra = {field: _coerce(row.get(col)) for field, col in prop_cols.items() if col}
        prov = ProvenanceRecord(
            id=new_id(), tenant_id=mapping.tenant_id, kind=ProvenanceKind.etl,
            generated_by="etl:import", derived_from=[doc.id],
        )
        term = ent.Term(
            tenant_id=mapping.tenant_id, node_key=node_key, standard_name=std_name,
            term_type=term_type, source=ent.TermSource.etl, extra_properties=extra,
            provenance_id=prov.id,
        )
        await ent.upsert_term(conn, term)
        await prov_store.insert_provenance(conn, prov)
        entities_created += 1

        for rel in rel_maps:
            obj_col = rel.get("object_node_key_column")
            obj_key = row.get(obj_col) if obj_col else ""
            if not obj_key:
                continue
            obj_term_type = rel.get("object_term_type")
            if obj_term_type:
                obj_std = (row.get(rel.get("object_standard_name_column")) if
                           rel.get("object_standard_name_column") else obj_key)
                obj_term = ent.Term(
                    tenant_id=mapping.tenant_id, node_key=obj_key,
                    standard_name=obj_std or obj_key, term_type=obj_term_type,
                    source=ent.TermSource.etl,
                )
                await ent.upsert_term(conn, obj_term)
            fact_prov = ProvenanceRecord(
                id=new_id(), tenant_id=mapping.tenant_id, kind=ProvenanceKind.etl,
                generated_by="etl:import", derived_from=[doc.id],
            )
            fact = ent.Fact(
                tenant_id=mapping.tenant_id, subject=node_key,
                predicate=rel.get("relation_type", ""), object=obj_key,
                provenance_id=fact_prov.id,
            )
            await ent.write_fact(conn, fact)
            await prov_store.insert_provenance(conn, fact_prov)
            facts_created += 1

    return {
        "entities_created": entities_created,
        "facts_created": facts_created,
        "rows": len(records),
    }


def _map_row(mapping: EtlMapping, cm: dict, row: dict[str, str]) -> dict:
    node_key = _fill_template(mapping.node_key_template, row)
    std_col = cm.get("standard_name_column")
    std_name = (row.get(std_col) if std_col else "") or node_key
    props = {f: _coerce(row.get(c)) for f, c in (cm.get("property_columns") or {}).items() if c}
    return {"node_key": node_key or std_name, "standard_name": std_name, "properties": props}
