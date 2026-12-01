"""实体与事实 API。写操作落溯源记录。"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, status
from pydantic import BaseModel, Field

from ontic.api.deps import DbConn, TenantId
from ontic.domain import entities as ent
from ontic.domain.entities import Term, TermSource
from ontic.provenance import store as prov_store
from ontic.provenance.model import ProvenanceKind, ProvenanceRecord

router = APIRouter(tags=["entities"])


class TermIn(BaseModel):
    node_key: str = ""
    standard_name: str
    term_type: str
    extra_properties: dict = Field(default_factory=dict)


class FactIn(BaseModel):
    subject: str
    predicate: str
    object: str | int | float | None = None
    valid_from: datetime | None = None
    valid_to: datetime | None = None


@router.get("/terms")
async def list_terms(
    conn: DbConn, tenant_id: TenantId, term_type: str | None = None,
    limit: int | None = 1000, offset: int = 0,
):
    terms = await ent.list_terms(conn, tenant_id, term_type, limit=limit, offset=offset)
    count_sql = "SELECT COUNT(*) FROM terms WHERE tenant_id = ?"
    count_params: list = [tenant_id]
    if term_type is not None:
        count_sql += " AND term_type = ?"
        count_params.append(term_type)
    total = (await (await conn.execute(count_sql, count_params)).fetchone())[0]
    return {
        "terms": [t.model_dump() for t in terms],
        "total": total, "limit": limit, "offset": offset,
    }


@router.post("/terms", status_code=status.HTTP_201_CREATED)
async def upsert_term(body: TermIn, conn: DbConn, tenant_id: TenantId):
    prov = ProvenanceRecord(
        id=ent.new_id(), tenant_id=tenant_id, kind=ProvenanceKind.manual,
        attributed_to=None, generated_by="api:upsert_term",
    )
    term = Term(
        tenant_id=tenant_id, node_key=body.node_key, standard_name=body.standard_name,
        term_type=body.term_type, source=TermSource.manual,
        extra_properties=body.extra_properties, provenance_id=prov.id,
    )
    node_key = await ent.upsert_term(conn, term)
    await prov_store.insert_provenance(conn, prov)
    return {"node_key": node_key, "provenance_id": prov.id}


@router.get("/terms/{node_key}")
async def get_term(node_key: str, conn: DbConn, tenant_id: TenantId):
    term = await ent.get_term(conn, tenant_id, node_key)
    if term is None:
        return {"term": None}
    return {"term": term.model_dump()}


@router.get("/facts")
async def list_facts(
    conn: DbConn, tenant_id: TenantId, subject: str | None = None,
    limit: int | None = 1000, offset: int = 0,
):
    facts = await ent.list_facts(conn, tenant_id, subject, limit=limit, offset=offset)
    count_sql = "SELECT COUNT(*) FROM facts WHERE tenant_id = ?"
    count_params: list = [tenant_id]
    if subject is not None:
        count_sql += " AND subject = ?"
        count_params.append(subject)
    total = (await (await conn.execute(count_sql, count_params)).fetchone())[0]
    return {
        "facts": [f.model_dump() for f in facts],
        "total": total, "limit": limit, "offset": offset,
    }


@router.post("/facts", status_code=status.HTTP_201_CREATED)
async def write_fact(body: FactIn, conn: DbConn, tenant_id: TenantId):
    prov = ProvenanceRecord(
        id=ent.new_id(), tenant_id=tenant_id, kind=ProvenanceKind.manual,
        generated_by="api:write_fact",
    )
    fact = ent.Fact(
        tenant_id=tenant_id, subject=body.subject, predicate=body.predicate,
        object=body.object, valid_from=body.valid_from, valid_to=body.valid_to,
        provenance_id=prov.id,
    )
    # 先写事实（内部做约束校验 + 图后端同步），校验失败则不留孤儿溯源；成功后落溯源。
    fact_id = await ent.write_fact(conn, fact)
    await prov_store.insert_provenance(conn, prov)
    return {"fact_id": fact_id, "provenance_id": prov.id}
