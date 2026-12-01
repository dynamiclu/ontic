"""租户路由：当前账号可访问的租户列表。

R0 起从账号的 `account_tenants` 读；admin 返回全部启用中的租户。
"""

from __future__ import annotations

from fastapi import APIRouter

from ontic.api.deps import CurrentAccount, DbConn
from ontic.domain import accounts as acct

router = APIRouter(prefix="/tenants", tags=["tenants"])


@router.get("")
async def list_tenants(conn: DbConn, account: CurrentAccount):
    if account.is_admin:
        rows = await conn.execute_fetchall(
            "SELECT tenant_id, name, status, created_at FROM tenants "
            "WHERE status = 'active' ORDER BY tenant_id"
        )
        tenants = [
            {"tenant_id": r["tenant_id"], "name": r["name"], "status": r["status"]}
            for r in rows
        ]
    else:
        tenant_ids = await acct.list_account_tenants(conn, account.id)
        tenants = [{"tenant_id": t, "name": None, "status": "active"} for t in tenant_ids]
    return {"tenants": tenants}
