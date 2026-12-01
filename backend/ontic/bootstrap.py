"""启动播种：bootstrap 管理员 + 默认租户，幂等。

生产/测试/开发三处统一入口：`seed_bootstrap(conn)`。开发零配置下也能登录并有一个
可用租户；测试 fixture 复用同一入口，保证「登录拿 token」的路径真实走通。
"""

from __future__ import annotations

import aiosqlite

from ontic.config import get_settings
from ontic.domain.accounts import (
    AccountRole,
    TenantMembershipRole,
    assign_tenant,
    create_account,
    get_account_by_email,
    now_iso,
)


async def _ensure_tenant(conn: aiosqlite.Connection, tenant_id: str, name: str) -> None:
    cursor = await conn.execute("SELECT 1 FROM tenants WHERE tenant_id = ?", (tenant_id,))
    if await cursor.fetchone() is None:
        await conn.execute(
            "INSERT INTO tenants (tenant_id, name, status, created_at) VALUES (?, ?, 'active', ?)",
            (tenant_id, name, now_iso()),
        )
        await conn.commit()


async def seed_bootstrap(conn: aiosqlite.Connection) -> None:
    """幂等播种 bootstrap 管理员 + 默认租户（admin 为 owner）。"""
    settings = get_settings()
    email = settings.bootstrap_admin_email
    admin = await get_account_by_email(conn, email)
    if admin is None:
        admin = await create_account(
            conn,
            email=email,
            password=settings.bootstrap_admin_password,
            name="Bootstrap Admin",
            role=AccountRole.admin,
        )
    await _ensure_tenant(conn, "default", "Default tenant")
    await assign_tenant(conn, admin.id, "default", TenantMembershipRole.owner)
