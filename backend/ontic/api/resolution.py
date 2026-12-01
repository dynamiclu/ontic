"""实体消解 API：重复检测 + 保溯源合并。"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from ontic.api.deps import DbConn, TenantId
from ontic.domain import resolution as resolution_svc

router = APIRouter(prefix="/resolution", tags=["resolution"])


class MergeIn(BaseModel):
    canonical: str
    duplicates: list[str]


@router.get("/duplicates")
async def duplicates(conn: DbConn, tenant_id: TenantId):
    return {"duplicates": await resolution_svc.detect_duplicates(conn, tenant_id)}


@router.post("/merge")
async def merge(body: MergeIn, conn: DbConn, tenant_id: TenantId):
    return await resolution_svc.merge_terms(conn, tenant_id, body.canonical, body.duplicates)
