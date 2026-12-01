"""应用管理 API：应用 CRUD / 会话 / 消息游标翻页 / 分享链接 / 运行日志。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from ontic.api.deps import CurrentAccount, DbConn, TenantId
from ontic.domain import apps as app_domain
from ontic.domain.apps import App

router = APIRouter(tags=["apps"])


class AppIn(BaseModel):
    name: str
    description: str = ""
    system_prompt: str = ""
    model_cfg: dict = Field(default_factory=dict, alias="model_config")
    tools: list = Field(default_factory=list)
    knowledge_scope: dict = Field(default_factory=dict)
    visibility: str = "private"


class AppPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    system_prompt: str | None = None
    model_cfg: dict | None = Field(default=None, alias="model_config")
    tools: list | None = None
    knowledge_scope: dict | None = None
    visibility: str | None = None


class ShareIn(BaseModel):
    expires_at: str | None = None  # ISO-8601；为空则永久有效


@router.post("/apps", status_code=status.HTTP_201_CREATED)
async def create_app(body: AppIn, conn: DbConn, tenant_id: TenantId, account: CurrentAccount):
    app = App(tenant_id=tenant_id, created_by=account.id, **body.model_dump(by_alias=True))
    created = await app_domain.create_app(conn, app)
    return {"app": created.model_dump(by_alias=True)}


@router.get("/apps")
async def list_apps(conn: DbConn, tenant_id: TenantId):
    apps = [a.model_dump(by_alias=True) for a in await app_domain.list_apps(conn, tenant_id)]
    return {"apps": apps}


@router.get("/apps/{app_id}")
async def get_app(app_id: str, conn: DbConn, tenant_id: TenantId):
    app = await app_domain.get_app(conn, tenant_id, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="应用不存在")
    return {"app": app.model_dump(by_alias=True)}


@router.patch("/apps/{app_id}")
async def patch_app(app_id: str, body: AppPatch, conn: DbConn, tenant_id: TenantId):
    app = await app_domain.update_app(
        conn, tenant_id, app_id, **body.model_dump(exclude_none=True, by_alias=True)
    )
    if app is None:
        raise HTTPException(status_code=404, detail="应用不存在")
    return {"app": app.model_dump(by_alias=True)}


@router.delete("/apps/{app_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_app(app_id: str, conn: DbConn, tenant_id: TenantId):
    if not await app_domain.delete_app(conn, tenant_id, app_id):
        raise HTTPException(status_code=404, detail="应用不存在")


@router.post("/apps/{app_id}/share")
async def share_app(
    app_id: str, conn: DbConn, tenant_id: TenantId, body: ShareIn | None = None,
):
    app = await app_domain.enable_share(
        conn, tenant_id, app_id, expires_at=body.expires_at if body else None
    )
    if app is None:
        raise HTTPException(status_code=404, detail="应用不存在")
    return {
        "share_slug": app.share_slug,
        "share_enabled": app.share_enabled,
        "share_expires_at": app.share_expires_at,
    }


@router.delete("/apps/{app_id}/share", status_code=status.HTTP_204_NO_CONTENT)
async def unshare_app(app_id: str, conn: DbConn, tenant_id: TenantId):
    if await app_domain.disable_share(conn, tenant_id, app_id) is None:
        raise HTTPException(status_code=404, detail="应用不存在")


@router.get("/apps/{app_id}/sessions")
async def list_sessions(app_id: str, conn: DbConn, tenant_id: TenantId):
    return {
        "sessions": [
            s.model_dump() for s in await app_domain.list_sessions(conn, tenant_id, app_id)
        ]
    }


@router.post("/apps/{app_id}/sessions", status_code=status.HTTP_201_CREATED)
async def create_session(
    app_id: str, conn: DbConn, tenant_id: TenantId, account: CurrentAccount
):
    app = await app_domain.get_app(conn, tenant_id, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="应用不存在")
    session = await app_domain.create_session(
        conn, app_id=app_id, tenant_id=tenant_id, account_id=account.id
    )
    return {"session": session.model_dump()}


@router.get("/apps/{app_id}/runs")
async def list_runs(app_id: str, conn: DbConn, tenant_id: TenantId):
    return {"runs": await app_domain.list_runs(conn, tenant_id, app_id)}


@router.get("/apps/{app_id}/usage")
async def usage(app_id: str, conn: DbConn, tenant_id: TenantId):
    rows = await conn.execute_fetchall(
        "SELECT status, latency_ms FROM agent_runs WHERE tenant_id = ? AND app_id = ?",
        (tenant_id, app_id),
    )
    total = len(rows)
    latencies = [r["latency_ms"] for r in rows if r["latency_ms"] is not None]
    errors = sum(1 for r in rows if r["status"] == "error")
    return {
        "ask_count": total,
        "avg_latency_ms": round(sum(latencies) / len(latencies), 1) if latencies else None,
        "error_count": errors,
    }


@router.get("/sessions/{session_id}/messages")
async def list_messages(
    session_id: str, conn: DbConn, tenant_id: TenantId,
    before: str | None = None, limit: int = 20,
):
    session = await app_domain.get_session(conn, tenant_id, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    return await app_domain.list_messages(conn, tenant_id, session_id, before=before, limit=limit)


# ---- 分享（匿名只读，无认证）----


@router.get("/share/{slug}")
async def share_landing(slug: str, conn: DbConn):
    app = await app_domain.get_app_by_slug(conn, slug)
    if app is None:
        raise HTTPException(status_code=404, detail="分享链接不存在或已关闭")
    return {"app": {"id": app.id, "name": app.name, "description": app.description}}
