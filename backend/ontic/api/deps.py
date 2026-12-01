"""依赖注入：租户上下文 + 账号认证 + RBAC。

原则（继承 customer_rag）：`tenant_id` 是唯一隔离维度，从认证层注入、业务代码不可绕过。
R0 起替换裸 header 占位：JWT → account → 校验 `account_tenants` → 注入 tenant_id。
- admin 全局可访问所有租户；user 仅能访问 `account_tenants` 里的租户。
- 跨租户访问不是「暂不支持」，而是主动判为 403 缺陷。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

import aiosqlite
from fastapi import Depends, Header, HTTPException, status

from ontic.db import get_conn
from ontic.domain.accounts import (
    Account,
    AccountStatus,
    get_account,
    is_tenant_member,
    list_account_tenants,
)
from ontic.domain.auth import InvalidTokenError, TokenType, decode_token
from ontic.graph import get_graph_backend
from ontic.graph.base import GraphBackend


async def get_db() -> AsyncIterator[aiosqlite.Connection]:
    """每个请求一条连接，用完即关。文件库各请求独立连接即可；生产切 PostgreSQL 后由连接池接管。"""
    conn = await get_conn()
    try:
        yield conn
    finally:
        await conn.close()


DbConn = Annotated[aiosqlite.Connection, Depends(get_db)]


async def _bearer_token(authorization: str | None) -> str | None:
    if not authorization or not authorization.startswith("Bearer "):
        return None
    return authorization.removeprefix("Bearer ").strip()


async def current_account(
    conn: DbConn,
    authorization: Annotated[str | None, Header()] = None,
) -> Account:
    """从 `Authorization: Bearer <access_token>` 解析账号。无效/过期/停用一律 401。"""
    token = await _bearer_token(authorization)
    if token is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="missing access token"
        )
    try:
        payload = decode_token(token, TokenType.access)
    except InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid or expired token"
        ) from None
    account = await get_account(conn, payload["sub"])
    if account is None or account.status != AccountStatus.active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="account unavailable"
        )
    return account


CurrentAccount = Annotated[Account, Depends(current_account)]


async def current_tenant_id(
    conn: DbConn,
    account: CurrentAccount,
    x_tenant_id: Annotated[str | None, Header()] = None,
) -> str:
    """解析请求目标租户并校验账号访问权。

    租户选择仍走 `X-Tenant-Id`（多租户用户需显式指定），但不再盲目信任：
    user 必须是 account_tenants 成员；admin 全局放行。header 缺失时：
    user 只有一个租户则默认之，否则 400；admin 必须显式指定。
    """
    if not x_tenant_id:
        if not account.is_admin:
            tenants = await list_account_tenants(conn, account.id)
            if len(tenants) == 1:
                return tenants[0]
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="missing tenant_id"
        )
    if not await is_tenant_member(conn, account, x_tenant_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"account has no access to tenant {x_tenant_id!r}",
        )
    return x_tenant_id


TenantId = Annotated[str, Depends(current_tenant_id)]


async def require_admin(account: CurrentAccount) -> Account:
    """仅 admin 可通过；用于系统配置、账号管理、审计日志等全局端点。"""
    if not account.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="admin only"
        )
    return account


AdminAccount = Annotated[Account, Depends(require_admin)]


async def get_graph() -> GraphBackend:
    """图后端单例（写通镜像）。测试里通过依赖覆盖换成内存实例。"""
    return get_graph_backend()


Graph = Annotated[GraphBackend, Depends(get_graph)]
