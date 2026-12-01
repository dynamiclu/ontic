"""溯源与 RDF 导出 API。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import PlainTextResponse

from ontic.api.deps import DbConn, TenantId
from ontic.domain import ontology as onto
from ontic.provenance import export as prov_export
from ontic.provenance import store as prov_store

router = APIRouter(tags=["provenance"])


@router.get("/provenance")
async def list_provenance(conn: DbConn, tenant_id: TenantId):
    return {
        "provenance": [r.model_dump() for r in await prov_store.list_provenance(conn, tenant_id)]
    }


@router.get("/provenance/{record_id}")
async def get_provenance(record_id: str, conn: DbConn, tenant_id: TenantId):
    record = await prov_store.get_provenance(conn, record_id)
    if record is None or record.tenant_id != tenant_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="provenance not found")
    return record.model_dump()


@router.get("/provenance/export/prov", response_class=PlainTextResponse)
async def export_prov(conn: DbConn, tenant_id: TenantId):
    records = await prov_store.list_provenance(conn, tenant_id)
    return prov_export.export_prov(records)


@router.get("/ontology/export/ttl", response_class=PlainTextResponse)
async def export_ontology_ttl(conn: DbConn, tenant_id: TenantId):
    term_types = await onto.list_term_types(conn, tenant_id, status="confirmed")
    relation_types = await onto.list_relation_types(conn, tenant_id, status="confirmed")
    return prov_export.export_ontology(term_types, relation_types)


@router.get("/ontology/export/skos", response_class=PlainTextResponse)
async def export_skos(conn: DbConn, tenant_id: TenantId):
    vocabulary = await onto.list_vocabulary(conn, tenant_id)
    return prov_export.export_skos(vocabulary)
