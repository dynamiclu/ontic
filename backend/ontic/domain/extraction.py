"""LLM 抽取候选 + 人工审核：候选 CRUD、审核动作、审核通过写图。

继承纪律：LLM 抽取写入前必须过人工审核队列；evidence_tier 由确定性代码算，不由 LLM 自报。
- `approve`：实体候选 → upsert term；关系候选 → 双方实体存在后写 fact。全程带 PROV-O 溯源
  （kind=extraction，wasDerivedFrom 指向源文档）。
- `reject` / `patch`（改实体名/类型/关系/node_key）在审核队列里完成，不影响图。
"""

from __future__ import annotations

import enum
import json
import uuid
from datetime import UTC, datetime

import aiosqlite
from pydantic import BaseModel, Field

from ontic.domain import entities as ent
from ontic.domain.documents import get_document
from ontic.provenance import store as prov_store
from ontic.provenance.model import ProvenanceKind, ProvenanceRecord


def new_id() -> str:
    return uuid.uuid4().hex


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


class CandidateKind(enum.StrEnum):
    entity = "entity"
    relation = "relation"


class CandidateStatus(enum.StrEnum):
    pending = "pending"
    approved = "approved"
    rejected = "rejected"
    merged = "merged"


class Candidate(BaseModel):
    id: str = Field(default_factory=new_id)
    batch_id: str
    tenant_id: str
    kind: CandidateKind
    subject_name: str
    term_type: str | None = None
    relation_type: str | None = None
    object_name: str | None = None
    confidence: float | None = None
    source_text: str | None = None
    page_chunk_ref: str | None = None
    evidence_tier: str = "located"
    status: CandidateStatus = CandidateStatus.pending
    reviewed_by: str | None = None
    reviewed_at: str | None = None
    created_at: str | None = None


def compute_evidence_tier(source_text: str | None) -> str:
    """证据档位由确定性代码算：有逐字引用 → located；否则 inferred（单文档无互证）。"""
    return "located" if source_text else "inferred"


async def run_extraction(
    conn: aiosqlite.Connection, tenant_id: str, document_id: str, extractor
) -> tuple[str, int]:
    """编排抽取：取分块 → 调 extractor（LLM）→ 落候选。返回 (batch_id, 候选数)。"""
    doc = await get_document(conn, tenant_id, document_id)
    if doc is None:
        raise ValueError("文档不存在")
    chunks = await _list_chunk_texts(conn, tenant_id, document_id)
    if not chunks:
        raise ValueError("文档尚未分块，无法抽取")

    from ontic.domain import ontology as ont

    term_types = [t.value for t in await ont.list_term_types(conn, tenant_id, status="confirmed")]
    relation_types = [
        r.relation_type for r in await ont.list_relation_types(conn, tenant_id, status="confirmed")
    ]
    ontology_context = {
        "term_types": term_types,
        "relation_types": relation_types,
    }

    raw = await extractor(chunks, ontology_context)
    batch_id = await create_batch(conn, tenant_id, document_id)
    candidates = [_raw_to_candidate(batch_id, tenant_id, item) for item in raw]
    await insert_candidates(conn, candidates)
    return batch_id, len(candidates)


def _raw_to_candidate(batch_id: str, tenant_id: str, item: dict) -> Candidate:
    kind = item.get("kind", "entity")
    return Candidate(
        batch_id=batch_id,
        tenant_id=tenant_id,
        kind=CandidateKind(kind),
        subject_name=item.get("subject_name", ""),
        term_type=item.get("term_type"),
        relation_type=item.get("relation_type"),
        object_name=item.get("object_name"),
        confidence=item.get("confidence"),
        source_text=item.get("source_text"),
        page_chunk_ref=item.get("page_chunk_ref"),
        evidence_tier=compute_evidence_tier(item.get("source_text")),
    )


async def _list_chunk_texts(
    conn: aiosqlite.Connection, tenant_id: str, document_id: str
) -> list[str]:
    rows = await conn.execute_fetchall(
        "SELECT content FROM document_chunks WHERE tenant_id = ? AND document_id = ? "
        "ORDER BY chunk_index",
        (tenant_id, document_id),
    )
    return [r["content"] for r in rows]


async def create_batch(conn: aiosqlite.Connection, tenant_id: str, document_id: str) -> str:
    batch_id = new_id()
    await conn.execute(
        "INSERT INTO extraction_batches (id, tenant_id, document_id, status, created_at) "
        "VALUES (?, ?, ?, 'pending', ?)",
        (batch_id, tenant_id, document_id, now_iso()),
    )
    await conn.commit()
    return batch_id


async def insert_candidates(conn: aiosqlite.Connection, candidates: list[Candidate]) -> None:
    for c in candidates:
        c.created_at = now_iso()
        await conn.execute(
            """
            INSERT INTO extraction_candidates
                (id, batch_id, tenant_id, kind, subject_name, term_type, relation_type,
                 object_name, confidence, source_text, page_chunk_ref, evidence_tier,
                 status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
            """,
            (
                c.id, c.batch_id, c.tenant_id, c.kind.value, c.subject_name, c.term_type,
                c.relation_type, c.object_name, c.confidence, c.source_text,
                c.page_chunk_ref, c.evidence_tier, c.created_at,
            ),
        )
    await conn.commit()


async def list_candidates(
    conn: aiosqlite.Connection, tenant_id: str, *, status: str | None = None,
    batch_id: str | None = None,
) -> list[Candidate]:
    q = "SELECT * FROM extraction_candidates WHERE tenant_id = ?"
    params: list = [tenant_id]
    if status:
        q += " AND status = ?"
        params.append(status)
    if batch_id:
        q += " AND batch_id = ?"
        params.append(batch_id)
    q += " ORDER BY created_at"
    rows = await conn.execute_fetchall(q, tuple(params))
    return [_row_to_candidate(r) for r in rows]


async def get_candidate(
    conn: aiosqlite.Connection, tenant_id: str, candidate_id: str
) -> Candidate | None:
    cursor = await conn.execute(
        "SELECT * FROM extraction_candidates WHERE id = ? AND tenant_id = ?",
        (candidate_id, tenant_id),
    )
    r = await cursor.fetchone()
    return _row_to_candidate(r) if r is not None else None


async def update_candidate(
    conn: aiosqlite.Connection, tenant_id: str, candidate_id: str, **fields
) -> Candidate | None:
    candidate = await get_candidate(conn, tenant_id, candidate_id)
    if candidate is None:
        return None
    allowed = {
        "subject_name", "term_type", "relation_type", "object_name",
    }
    updates: dict = {}
    for key, value in fields.items():
        if key in allowed and value is not None:
            updates[key] = value
    if updates:
        assignments = ", ".join(f"{k} = ?" for k in updates)
        await conn.execute(
            f"UPDATE extraction_candidates SET {assignments} WHERE id = ? AND tenant_id = ?",
            (*updates.values(), candidate_id, tenant_id),
        )
        await conn.commit()
    return await get_candidate(conn, tenant_id, candidate_id)


async def reject(
    conn: aiosqlite.Connection, tenant_id: str, candidate_id: str, reviewer: str
) -> Candidate | None:
    return await _set_status(conn, tenant_id, candidate_id, CandidateStatus.rejected, reviewer)


async def approve(
    conn: aiosqlite.Connection, tenant_id: str, candidate_id: str, reviewer: str
) -> Candidate:
    """审核通过写图。返回候选；写图失败抛错（由 API 转 400），不静默。"""
    candidate = await get_candidate(conn, tenant_id, candidate_id)
    if candidate is None:
        raise ValueError("候选不存在")
    doc = await _document_of(conn, candidate)
    doc_id = doc.id if doc else None

    if candidate.kind == CandidateKind.entity:
        term = ent.Term(
            tenant_id=candidate.tenant_id, node_key=candidate.subject_name,
            standard_name=candidate.subject_name,
            term_type=candidate.term_type or "", source=ent.TermSource.review,
        )
        await ent.upsert_term(conn, term)
        await _write_prov(conn, candidate, doc_id)
    else:  # relation
        await _approve_relation(conn, candidate, doc_id)

    updated = await _set_status(conn, tenant_id, candidate_id, CandidateStatus.approved, reviewer)
    return updated


async def _approve_relation(
    conn: aiosqlite.Connection, candidate: Candidate, doc_id: str | None
) -> None:
    if not candidate.relation_type:
        raise ValueError("关系候选缺少 relation_type")
    # 主体：存在则复用，否则按候选 term_type 创建。
    subject_key = candidate.subject_name
    subject_term = await _find_term_by_name(conn, candidate.tenant_id, candidate.subject_name)
    if subject_term is None:
        if not candidate.term_type:
            raise ValueError("主体实体不存在，且候选缺少 term_type，无法创建")
        await ent.upsert_term(conn, ent.Term(
            tenant_id=candidate.tenant_id, node_key=subject_key,
            standard_name=candidate.subject_name, term_type=candidate.term_type,
            source=ent.TermSource.review,
        ))
    # 客体：必须先存在（审核时先通过实体候选）。
    object_term = await _find_term_by_name(conn, candidate.tenant_id, candidate.object_name or "")
    if object_term is None:
        raise ValueError(f"客体实体 {candidate.object_name!r} 不存在，请先审核通过其实体候选")

    prov = ProvenanceRecord(
        id=new_id(), tenant_id=candidate.tenant_id, kind=ProvenanceKind.extraction,
        generated_by="review:approve", derived_from=[doc_id] if doc_id else [],
    )
    fact = ent.Fact(
        tenant_id=candidate.tenant_id, subject=subject_key,
        predicate=candidate.relation_type, object=object_term.node_key,
        provenance_id=prov.id,
    )
    await ent.write_fact(conn, fact)
    await prov_store.insert_provenance(conn, prov)


async def _find_term_by_name(conn: aiosqlite.Connection, tenant_id: str, name: str):
    cursor = await conn.execute(
        "SELECT * FROM terms WHERE tenant_id = ? AND standard_name = ? LIMIT 1",
        (tenant_id, name),
    )
    r = await cursor.fetchone()
    if r is None:
        return None
    return ent.Term(
        tenant_id=r["tenant_id"], node_key=r["node_key"], standard_name=r["standard_name"],
        term_type=r["term_type"], source=r["source"],
        extra_properties=json.loads(r["extra_properties"] or "{}"),
    )


async def _document_of(conn: aiosqlite.Connection, candidate: Candidate):
    cursor = await conn.execute(
        "SELECT document_id FROM extraction_batches WHERE id = ?", (candidate.batch_id,)
    )
    r = await cursor.fetchone()
    if r is None:
        return None
    return await get_document(conn, candidate.tenant_id, r["document_id"])


async def _write_prov(conn: aiosqlite.Connection, candidate: Candidate, doc_id: str | None) -> None:
    prov = ProvenanceRecord(
        id=new_id(), tenant_id=candidate.tenant_id, kind=ProvenanceKind.extraction,
        generated_by="review:approve", derived_from=[doc_id] if doc_id else [],
    )
    await prov_store.insert_provenance(conn, prov)


async def _set_status(
    conn: aiosqlite.Connection, tenant_id: str, candidate_id: str,
    status: CandidateStatus, reviewer: str,
) -> Candidate | None:
    await conn.execute(
        "UPDATE extraction_candidates SET status = ?, reviewed_by = ?, "
        "reviewed_at = ? WHERE id = ? AND tenant_id = ?",
        (status.value, reviewer, now_iso(), candidate_id, tenant_id),
    )
    await conn.commit()
    return await get_candidate(conn, tenant_id, candidate_id)


def _row_to_candidate(r: aiosqlite.Row) -> Candidate:
    return Candidate(
        id=r["id"], batch_id=r["batch_id"], tenant_id=r["tenant_id"], kind=r["kind"],
        subject_name=r["subject_name"], term_type=r["term_type"], relation_type=r["relation_type"],
        object_name=r["object_name"], confidence=r["confidence"], source_text=r["source_text"],
        page_chunk_ref=r["page_chunk_ref"], evidence_tier=r["evidence_tier"], status=r["status"],
        reviewed_by=r["reviewed_by"], reviewed_at=r["reviewed_at"], created_at=r["created_at"],
    )
