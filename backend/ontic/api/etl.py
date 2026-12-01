"""ETL 映射 API：保存列映射 → 预览 → 执行确定性导入。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from ontic.api.deps import DbConn, TenantId
from ontic.domain import etl as etl_domain
from ontic.domain.etl import EtlMapping

router = APIRouter(prefix="/etl", tags=["etl"])


class MappingIn(BaseModel):
    document_id: str
    sheet: str | None = None
    column_mappings: dict = Field(default_factory=dict)
    node_key_template: str | None = None


@router.post("/mappings", status_code=status.HTTP_201_CREATED)
async def save_mapping(body: MappingIn, conn: DbConn, tenant_id: TenantId):
    mapping = EtlMapping(
        tenant_id=tenant_id,
        document_id=body.document_id,
        sheet=body.sheet,
        column_mappings=body.column_mappings,
        node_key_template=body.node_key_template,
    )
    saved = await etl_domain.save_mapping(conn, mapping)
    return {"mapping": saved.model_dump()}


@router.get("/mappings")
async def list_mappings(conn: DbConn, tenant_id: TenantId, document_id: str | None = None):
    items = await etl_domain.list_mappings(conn, tenant_id, document_id=document_id)
    return {"mappings": [m.model_dump() for m in items]}


@router.post("/mappings/{mapping_id}/preview")
async def preview(mapping_id: str, conn: DbConn, tenant_id: TenantId):
    mapping = await etl_domain.get_mapping(conn, tenant_id, mapping_id)
    if mapping is None:
        raise HTTPException(status_code=404, detail="映射不存在")
    try:
        return await etl_domain.preview_etl(conn, mapping)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.post("/mappings/{mapping_id}/run")
async def run(mapping_id: str, conn: DbConn, tenant_id: TenantId):
    mapping = await etl_domain.get_mapping(conn, tenant_id, mapping_id)
    if mapping is None:
        raise HTTPException(status_code=404, detail="映射不存在")
    try:
        return await etl_domain.run_etl(conn, mapping)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
