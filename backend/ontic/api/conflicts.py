"""冲突检测 API。"""

from __future__ import annotations

from fastapi import APIRouter

from ontic.api.deps import DbConn, TenantId
from ontic.domain import conflicts as conflicts_svc

router = APIRouter(prefix="/conflicts", tags=["conflicts"])


@router.get("/facts")
async def fact_conflicts(conn: DbConn, tenant_id: TenantId):
    return {"conflicts": await conflicts_svc.detect_fact_conflicts(conn, tenant_id)}
