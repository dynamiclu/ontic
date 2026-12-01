"""抽取审核工作台 API：候选队列 + 通过 / 拒绝 / 修正。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ontic.api.deps import CurrentAccount, DbConn, TenantId
from ontic.domain import extraction as ext

router = APIRouter(prefix="/extraction", tags=["extraction"])


class CandidatePatch(BaseModel):
    subject_name: str | None = None
    term_type: str | None = None
    relation_type: str | None = None
    object_name: str | None = None


@router.get("/candidates")
async def list_candidates(
    conn: DbConn, tenant_id: TenantId, status: str | None = None, batch_id: str | None = None
):
    items = await ext.list_candidates(conn, tenant_id, status=status, batch_id=batch_id)
    return {"candidates": [c.model_dump() for c in items]}


@router.post("/candidates/{candidate_id}/approve")
async def approve(candidate_id: str, conn: DbConn, tenant_id: TenantId, account: CurrentAccount):
    try:
        updated = await ext.approve(conn, tenant_id, candidate_id, account.id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"candidate": updated.model_dump()}


@router.post("/candidates/{candidate_id}/reject")
async def reject(candidate_id: str, conn: DbConn, tenant_id: TenantId, account: CurrentAccount):
    updated = await ext.reject(conn, tenant_id, candidate_id, account.id)
    if updated is None:
        raise HTTPException(status_code=404, detail="候选不存在")
    return {"candidate": updated.model_dump()}


@router.patch("/candidates/{candidate_id}")
async def patch(
    candidate_id: str, body: CandidatePatch, conn: DbConn, tenant_id: TenantId
):
    updated = await ext.update_candidate(
        conn, tenant_id, candidate_id, **body.model_dump(exclude_none=True)
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="候选不存在")
    return {"candidate": updated.model_dump()}
