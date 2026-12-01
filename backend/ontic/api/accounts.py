"""账号管理 API（admin）。所有操作写审计日志。

- 建账号 / 列表 / 改角色·启停·重置密码 / 分配租户。
- 删除账号走「停用」而非物理删除（保留审计可追溯），故不提供 DELETE。
"""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, EmailStr

from ontic.api.deps import AdminAccount, DbConn
from ontic.domain import accounts as acct
from ontic.domain.accounts import AccountRole, AccountStatus, TenantMembershipRole
from ontic.domain.audit import write_audit_log

router = APIRouter(prefix="/accounts", tags=["accounts"])


class AccountCreate(BaseModel):
    email: EmailStr
    password: str
    name: str
    role: AccountRole = AccountRole.user


class AccountPatch(BaseModel):
    name: str | None = None
    role: AccountRole | None = None
    status: AccountStatus | None = None
    password: str | None = None


class TenantAssign(BaseModel):
    tenant_id: str
    role: TenantMembershipRole = TenantMembershipRole.member


def _public(account: acct.Account) -> dict:
    return {
        "id": account.id,
        "email": account.email,
        "name": account.name,
        "role": account.role.value,
        "status": account.status.value,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_account(body: AccountCreate, conn: DbConn, admin: AdminAccount):
    try:
        account = await acct.create_account(
            conn,
            email=body.email,
            password=body.password,
            name=body.name,
            role=body.role,
        )
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="email already exists") from None
    except acct.PasswordPolicyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    await write_audit_log(
        conn, action="account.create", account_id=admin.id,
        detail={"created": account.id, "email": account.email},
    )
    return _public(account)


@router.get("")
async def list_accounts(conn: DbConn, admin: AdminAccount):
    return {"accounts": [_public(a) for a in await acct.list_accounts(conn)]}


@router.patch("/{account_id}")
async def patch_account(account_id: str, body: AccountPatch, conn: DbConn, admin: AdminAccount):
    account = await acct.get_account(conn, account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="account not found")

    fields = {k: v for k, v in body.model_dump(exclude_none=True).items() if k != "password"}
    if fields:
        account = await acct.update_account(conn, account_id, **fields)
    if body.password is not None:
        try:
            await acct.set_password(conn, account_id, body.password)
        except acct.PasswordPolicyError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None

    await write_audit_log(
        conn, action="account.update", account_id=admin.id,
        detail={"target": account_id, "fields": list(body.model_dump(exclude_none=True))},
    )
    return _public(await acct.get_account(conn, account_id))


@router.post("/{account_id}/tenants")
async def assign_tenant(
    account_id: str, body: TenantAssign, conn: DbConn, admin: AdminAccount
):
    account = await acct.get_account(conn, account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="account not found")
    await acct.assign_tenant(conn, account_id, body.tenant_id, body.role)
    await write_audit_log(
        conn, action="account.assign_tenant", account_id=admin.id,
        detail={"target": account_id, "tenant_id": body.tenant_id, "role": body.role.value},
    )
    return {"account_id": account_id, "tenant_id": body.tenant_id, "role": body.role.value}
