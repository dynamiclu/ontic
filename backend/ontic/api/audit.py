"""审计日志 API（admin）：查看全量或按租户过滤的管理动作痕迹。"""

from __future__ import annotations

from fastapi import APIRouter

from ontic.api.deps import AdminAccount, DbConn
from ontic.domain import audit as audit_domain

router = APIRouter(prefix="/audit-logs", tags=["audit"])


@router.get("")
async def list_audit_logs(
    conn: DbConn, admin: AdminAccount, tenant_id: str | None = None, limit: int = 200
):
    logs = await audit_domain.list_audit_logs(conn, tenant_id=tenant_id, limit=limit)
    return {"audit_logs": logs}
