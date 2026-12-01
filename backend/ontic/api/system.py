"""系统配置 API（admin）：GET 回显（敏感值掩码），PUT 写入。"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from ontic.api.deps import AdminAccount, DbConn
from ontic.domain import system_config as cfg
from ontic.domain.audit import write_audit_log

router = APIRouter(prefix="/system", tags=["system"])


class ConfigPut(BaseModel):
    key: str
    value: object
    secret: bool | None = None


@router.get("/config")
async def get_config(conn: DbConn, admin: AdminAccount):
    return {"config": await cfg.list_configs(conn)}


@router.put("/config")
async def put_config(body: ConfigPut, conn: DbConn, admin: AdminAccount):
    await cfg.set_config(
        conn, body.key, body.value, secret=body.secret, updated_by=admin.id
    )
    await write_audit_log(
        conn, action="system.config", account_id=admin.id,
        detail={"key": body.key},
    )
    return {"key": body.key, "value": await cfg.get_config(conn, body.key)}
