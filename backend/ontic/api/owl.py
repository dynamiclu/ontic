"""本体 OWL 互操作 API：导出 / 导入（草稿）/ 应用导入。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from ontic.api.deps import CurrentAccount, DbConn, TenantId
from ontic.domain.documents import get_document
from ontic.ontology_interop import (
    apply_import,
    export_owl,
    import_owl,
    list_imports,
    parse_owl,
)
from ontic.storage import get_storage

router = APIRouter(prefix="/ontology", tags=["owl"])

_MEDIA_TYPES = {
    "turtle": "text/turtle",
    "rdfxml": "application/rdf+xml",
    "jsonld": "application/ld+json",
}


class ImportIn(BaseModel):
    document_id: str
    format: str | None = None


@router.post("/export/owl")
async def export_owl_endpoint(conn: DbConn, tenant_id: TenantId, format: str = "turtle"):
    if format not in _MEDIA_TYPES:
        raise HTTPException(status_code=400, detail=f"不支持的导出格式: {format}")
    content = await export_owl(conn, tenant_id, fmt=format)
    return Response(content=content, media_type=_MEDIA_TYPES[format])


@router.post("/import/owl")
async def import_owl_endpoint(
    body: ImportIn, conn: DbConn, tenant_id: TenantId, account: CurrentAccount
):
    doc = await get_document(conn, tenant_id, body.document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="文档不存在")
    storage = get_storage()
    data = await storage.read(doc.storage_key)
    try:
        parsed = parse_owl(data, body.format)
    except Exception as exc:  # rdflib 解析错误统一 400
        raise HTTPException(status_code=400, detail=f"OWL 解析失败: {exc}") from None
    return await import_owl(conn, tenant_id, doc.id, parsed, imported_by=account.id)


@router.post("/imports/{import_id}/apply")
async def apply_owl_import(import_id: str, conn: DbConn, tenant_id: TenantId):
    try:
        return await apply_import(conn, tenant_id, import_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@router.get("/imports")
async def list_owl_imports(conn: DbConn, tenant_id: TenantId):
    return {"imports": await list_imports(conn, tenant_id)}
