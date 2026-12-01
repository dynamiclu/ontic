"""本体工作台 API：实体类型 / 关系类型 / 约束 / 词汇表 + 草稿-确认生命周期。"""

from __future__ import annotations

from fastapi import APIRouter, status
from pydantic import BaseModel, Field

from ontic.api.deps import DbConn, TenantId
from ontic.domain import ontology as onto
from ontic.domain import ontology_lifecycle as lifecycle

router = APIRouter(prefix="/ontology", tags=["ontology"])


# ---- 请求体 ----

class TermTypeIn(BaseModel):
    value: str
    extra_fields: dict[str, str] = Field(default_factory=dict)
    node_key_template: str | None = None
    description: str | None = None


class RelationTypeIn(BaseModel):
    relation_type: str
    example_phrase: str | None = None


class ConstraintIn(BaseModel):
    subject_term_type: str
    relation_type: str
    object_term_type: str


class VocabularyIn(BaseModel):
    concept: str
    alt_labels: list[str] = Field(default_factory=list)
    broader: str | None = None
    definition: str | None = None


# ---- 实体类型 ----

@router.get("/term-types")
async def get_term_types(conn: DbConn, tenant_id: TenantId, status_: str | None = None):
    return {
        "term_types": [
            t.model_dump() for t in await onto.list_term_types(conn, tenant_id, status_)
        ]
    }


@router.post("/term-types", status_code=status.HTTP_201_CREATED)
async def create_term_type(body: TermTypeIn, conn: DbConn, tenant_id: TenantId):
    term_type = onto.TermType(
        tenant_id=tenant_id, value=body.value, extra_fields=body.extra_fields,
        node_key_template=body.node_key_template, description=body.description,
    )
    await onto.create_term_type(conn, term_type)
    return term_type.model_dump()


@router.delete("/term-types/{value}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_term_type(value: str, conn: DbConn, tenant_id: TenantId):
    await onto.delete_term_type(conn, tenant_id, value)


# ---- 关系类型 ----

@router.get("/relation-types")
async def get_relation_types(conn: DbConn, tenant_id: TenantId, status_: str | None = None):
    return {
        "relation_types": [
            r.model_dump() for r in await onto.list_relation_types(conn, tenant_id, status_)
        ]
    }


@router.post("/relation-types", status_code=status.HTTP_201_CREATED)
async def create_relation_type(body: RelationTypeIn, conn: DbConn, tenant_id: TenantId):
    rel = onto.RelationType(
        tenant_id=tenant_id, relation_type=body.relation_type, example_phrase=body.example_phrase
    )
    await onto.create_relation_type(conn, rel)
    return rel.model_dump()


@router.delete("/relation-types/{relation_type}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_relation_type(relation_type: str, conn: DbConn, tenant_id: TenantId):
    await onto.delete_relation_type(conn, tenant_id, relation_type)


# ---- 约束 ----

@router.get("/constraints")
async def get_constraints(conn: DbConn, tenant_id: TenantId, status_: str | None = None):
    return {
        "constraints": [
            c.model_dump() for c in await onto.list_constraints(conn, tenant_id, status_)
        ]
    }


@router.post("/constraints", status_code=status.HTTP_201_CREATED)
async def create_constraint(body: ConstraintIn, conn: DbConn, tenant_id: TenantId):
    c = onto.Constraint(
        tenant_id=tenant_id, subject_term_type=body.subject_term_type,
        relation_type=body.relation_type, object_term_type=body.object_term_type,
    )
    await onto.create_constraint(conn, c)
    return c.model_dump()


@router.delete("/constraints", status_code=status.HTTP_204_NO_CONTENT)
async def delete_constraint(
    conn: DbConn,
    tenant_id: TenantId,
    subject_term_type: str,
    relation_type: str,
    object_term_type: str,
):
    await onto.delete_constraint(
        conn, tenant_id, subject_term_type, relation_type, object_term_type
    )


# ---- 词汇表 ----

@router.get("/vocabulary")
async def get_vocabulary(conn: DbConn, tenant_id: TenantId):
    return {"vocabulary": [v.model_dump() for v in await onto.list_vocabulary(conn, tenant_id)]}


@router.post("/vocabulary", status_code=status.HTTP_201_CREATED)
async def upsert_vocabulary(body: VocabularyIn, conn: DbConn, tenant_id: TenantId):
    entry = onto.VocabularyEntry(
        tenant_id=tenant_id, concept=body.concept, alt_labels=body.alt_labels,
        broader=body.broader, definition=body.definition,
    )
    await onto.upsert_vocabulary(conn, entry)
    return entry.model_dump()


@router.delete("/vocabulary/{concept}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_vocabulary(concept: str, conn: DbConn, tenant_id: TenantId):
    await onto.delete_vocabulary(conn, tenant_id, concept)


# ---- 生命周期 ----

@router.post("/checkout")
async def checkout_draft(conn: DbConn, tenant_id: TenantId):
    await lifecycle.checkout_draft(conn, tenant_id)
    return {"ok": True}


@router.post("/confirm")
async def confirm_ontology(conn: DbConn, tenant_id: TenantId, actor: str | None = None):
    impact = await lifecycle.compute_data_impact(conn, tenant_id)
    promoted = await lifecycle.confirm_ontology(conn, tenant_id, actor=actor)
    return {"promoted": promoted, "impact": impact}


@router.get("/impact")
async def data_impact(conn: DbConn, tenant_id: TenantId):
    return await lifecycle.compute_data_impact(conn, tenant_id)


@router.get("/status")
async def ontology_status(conn: DbConn, tenant_id: TenantId):
    return {
        "confirmed": await lifecycle.is_ontology_confirmed(conn, tenant_id),
    }
