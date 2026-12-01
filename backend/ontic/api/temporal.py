"""时间旅行 API：有效时间快照 + 时间窗查询。"""

from __future__ import annotations

from fastapi import APIRouter, Query

from ontic.api.deps import DbConn, TenantId
from ontic.domain import temporal

router = APIRouter(prefix="/temporal", tags=["temporal"])


@router.get("/state")
async def state(conn: DbConn, tenant_id: TenantId, at: str = Query(...)):
    return await temporal.state_at(conn, tenant_id, at)


@router.get("/window")
async def window(
    conn: DbConn,
    tenant_id: TenantId,
    start: str = Query(...),
    end: str = Query(...),
):
    facts = await temporal.facts_in_window(conn, tenant_id, start, end)
    return {"facts": [f.model_dump() for f in facts]}
