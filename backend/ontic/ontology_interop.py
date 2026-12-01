"""本体 OWL 互操作：导出（ontic → OWL）与导入（OWL → 草稿本体）。

rdflib 只在这里被引用；业务代码不直接碰 RDF。导出是标准交换层，导入走草稿-确认生命周期
（`ontology_imports` 记录导入历史，apply 时调 confirm）。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from urllib.parse import quote

import aiosqlite
from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import OWL, RDF, RDFS, SKOS, XSD

from ontic.domain import ontology as ont
from ontic.domain.ontology import (
    Constraint,
    RelationType,
    TermType,
    VocabularyEntry,
)
from ontic.domain.ontology_lifecycle import confirm_ontology

ONTO = Namespace("urn:ontic:ontology/")


def new_id() -> str:
    return uuid.uuid4().hex


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _slug(text: str) -> str:
    return quote(text, safe="")


def _uri(segment: str) -> URIRef:
    return URIRef(ONTO + _slug(segment))


def _localname(uri: URIRef) -> str:
    s = str(uri)
    for sep in ("#", "/", ":"):
        s = s.rsplit(sep, 1)[-1]
    return s


_XSD_TO_VALUE_TYPE = {
    XSD.string: "string",
    XSD.integer: "integer",
    XSD.decimal: "number",
    XSD.double: "number",
    XSD.float: "number",
}

_VALUE_TYPE_TO_XSD = {
    "string": XSD.string,
    "number": XSD.decimal,
    "integer": XSD.integer,
}


# ---- 导出 ----


async def export_owl(conn: aiosqlite.Connection, tenant_id: str, fmt: str = "turtle") -> str:
    g = Graph()
    for prefix, ns in (("rdf", RDF), ("rdfs", RDFS), ("owl", OWL), ("skos", SKOS),
                       ("xsd", XSD), ("ontokb", ONTO)):
        g.bind(prefix, ns)

    term_types = await ont.list_term_types(conn, tenant_id, status="confirmed")
    relation_types = await ont.list_relation_types(conn, tenant_id, status="confirmed")
    constraints = await ont.list_constraints(conn, tenant_id, status="confirmed")
    vocabulary = await ont.list_vocabulary(conn, tenant_id)

    for tt in term_types:
        cls = _uri(tt.value)
        g.add((cls, RDF.type, OWL.Class))
        g.add((cls, RDFS.label, Literal(tt.value)))
        if tt.description:
            g.add((cls, RDFS.comment, Literal(tt.description)))
        for field, value_type in tt.extra_fields.items():
            prop = _uri(field)
            g.add((prop, RDF.type, OWL.DatatypeProperty))
            g.add((prop, RDFS.domain, cls))
            if value_type in _VALUE_TYPE_TO_XSD:
                g.add((prop, RDFS.range, _VALUE_TYPE_TO_XSD[value_type]))

    for rel in relation_types:
        prop = _uri(rel.relation_type)
        g.add((prop, RDF.type, OWL.ObjectProperty))
        g.add((prop, RDFS.label, Literal(rel.relation_type)))
        if rel.example_phrase:
            g.add((prop, RDFS.comment, Literal(rel.example_phrase)))

    for c in constraints:
        prop = _uri(c.relation_type)
        g.add((prop, RDFS.domain, _uri(c.subject_term_type)))
        g.add((prop, RDFS.range, _uri(c.object_term_type)))

    for v in vocabulary:
        concept = _uri(v.concept)
        g.add((concept, RDF.type, SKOS.Concept))
        g.add((concept, SKOS.prefLabel, Literal(v.concept)))
        for alt in v.alt_labels:
            g.add((concept, SKOS.altLabel, Literal(alt)))
        if v.broader:
            g.add((concept, SKOS.broader, _uri(v.broader)))
        if v.definition:
            g.add((concept, SKOS.definition, Literal(v.definition)))

    return g.serialize(format=fmt)


# ---- 导入 ----


def parse_owl(data: bytes, fmt: str | None = None) -> dict:
    """解析 OWL/RDF，映射回 ontic 的本体对象（不含 tenant，由调用方注入）。"""
    g = Graph()
    g.parse(data=data, format=fmt)

    term_types: dict[str, dict] = {}
    relation_types: dict[str, str | None] = {}
    constraints: list[dict] = []
    vocabulary: list[dict] = []

    def _name(uri: URIRef) -> str:
        label = g.value(uri, RDFS.label)
        return str(label) if label else _localname(uri)

    for cls in g.subjects(RDF.type, OWL.Class):
        value = _name(cls)
        if value and value not in term_types:
            comment = g.value(cls, RDFS.comment)
            term_types[value] = {
                "value": value,
                "extra_fields": {},
                "description": str(comment) if comment else None,
            }

    for prop in g.subjects(RDF.type, OWL.ObjectProperty):
        rel = _name(prop)
        if rel:
            relation_types[rel] = None
            comment = g.value(prop, RDFS.comment)
            if comment:
                relation_types[rel] = str(comment)

    for prop in g.subjects(RDF.type, OWL.DatatypeProperty):
        domain = g.value(prop, RDFS.domain)
        rng = g.value(prop, RDFS.range)
        if domain is None:
            continue
        subject_value = _name(domain)
        if subject_value not in term_types:
            term_types[subject_value] = {
                "value": subject_value, "extra_fields": {}, "description": None,
            }
        field = _name(prop)
        value_type = _XSD_TO_VALUE_TYPE.get(rng, "string")
        term_types[subject_value]["extra_fields"][field] = value_type

    for prop in g.subjects(RDF.type, OWL.ObjectProperty):
        domain = g.value(prop, RDFS.domain)
        rng = g.value(prop, RDFS.range)
        if domain is not None and rng is not None:
            constraints.append({
                "subject_term_type": _name(domain),
                "relation_type": _name(prop),
                "object_term_type": _name(rng),
            })

    for concept in g.subjects(RDF.type, SKOS.Concept):
        entry = {"concept": _name(concept), "alt_labels": [], "broader": None, "definition": None}
        for alt in g.objects(concept, SKOS.altLabel):
            entry["alt_labels"].append(str(alt))
        broader = g.value(concept, SKOS.broader)
        if broader is not None:
            entry["broader"] = _name(broader)
        definition = g.value(concept, SKOS.definition)
        if definition is not None:
            entry["definition"] = str(definition)
        vocabulary.append(entry)

    return {
        "term_types": list(term_types.values()),
        "relation_types": [
            {"relation_type": k, "example_phrase": v} for k, v in relation_types.items()
        ],
        "constraints": constraints,
        "vocabulary": vocabulary,
    }


async def _compute_diff(conn: aiosqlite.Connection, tenant_id: str, parsed: dict) -> dict:
    confirmed_tt = {t.value for t in await ont.list_term_types(conn, tenant_id, status="confirmed")}
    confirmed_rel = {
        r.relation_type for r in await ont.list_relation_types(conn, tenant_id, status="confirmed")
    }
    new_tt = [t["value"] for t in parsed["term_types"] if t["value"] not in confirmed_tt]
    new_rel = [
        r["relation_type"] for r in parsed["relation_types"]
        if r["relation_type"] not in confirmed_rel
    ]
    return {
        "new_term_types": new_tt,
        "new_relation_types": new_rel,
        "constraint_count": len(parsed["constraints"]),
        "vocabulary_count": len(parsed["vocabulary"]),
        "overlapping_term_types": [
            t["value"] for t in parsed["term_types"] if t["value"] in confirmed_tt
        ],
    }


async def import_owl(
    conn: aiosqlite.Connection,
    tenant_id: str,
    document_id: str | None,
    parsed: dict,
    imported_by: str | None,
) -> dict:
    """写草稿 + 记录 import（pending），返回 diff。apply 时再 confirm。"""
    for tt in parsed["term_types"]:
        await ont.create_term_type(conn, TermType(
            tenant_id=tenant_id, value=tt["value"],
            extra_fields=tt.get("extra_fields", {}),
            description=tt.get("description"),
        ))
    for rel in parsed["relation_types"]:
        await ont.create_relation_type(conn, RelationType(
            tenant_id=tenant_id, relation_type=rel["relation_type"],
            example_phrase=rel.get("example_phrase"),
        ))
    for c in parsed["constraints"]:
        await ont.create_constraint(conn, Constraint(
            tenant_id=tenant_id, subject_term_type=c["subject_term_type"],
            relation_type=c["relation_type"], object_term_type=c["object_term_type"],
        ))
    for v in parsed["vocabulary"]:
        await ont.upsert_vocabulary(conn, VocabularyEntry(
            tenant_id=tenant_id, concept=v["concept"], alt_labels=v["alt_labels"],
            broader=v["broader"], definition=v["definition"],
        ))

    diff = await _compute_diff(conn, tenant_id, parsed)
    import_id = new_id()
    await conn.execute(
        """
        INSERT INTO ontology_imports
            (id, tenant_id, document_id, imported_term_types, imported_relation_types,
             imported_constraints, status, imported_by, created_at)
        VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?)
        """,
        (
            import_id, tenant_id, document_id, len(parsed["term_types"]),
            len(parsed["relation_types"]), len(parsed["constraints"]), imported_by, now_iso(),
        ),
    )
    await conn.commit()
    return {"import_id": import_id, "diff": diff}


async def apply_import(conn: aiosqlite.Connection, tenant_id: str, import_id: str) -> dict:
    row = await (await conn.execute(
        "SELECT * FROM ontology_imports WHERE id = ? AND tenant_id = ?", (import_id, tenant_id)
    )).fetchone()
    if row is None:
        raise ValueError("导入记录不存在")
    promoted = await confirm_ontology(conn, tenant_id)
    await conn.execute(
        "UPDATE ontology_imports SET status = 'applied' WHERE id = ?", (import_id,)
    )
    await conn.commit()
    return {"import_id": import_id, "promoted": promoted}


async def list_imports(conn: aiosqlite.Connection, tenant_id: str) -> list[dict]:
    rows = await conn.execute_fetchall(
        "SELECT * FROM ontology_imports WHERE tenant_id = ? ORDER BY created_at DESC", (tenant_id,)
    )
    return [
        {
            "id": r["id"], "document_id": r["document_id"], "status": r["status"],
            "imported_term_types": r["imported_term_types"],
            "imported_relation_types": r["imported_relation_types"],
            "imported_constraints": r["imported_constraints"],
            "error": r["error"], "imported_by": r["imported_by"], "created_at": r["created_at"],
        }
        for r in rows
    ]
