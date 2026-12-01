"""认证 API：登录 / 登出 / 刷新 / 当前账号。

- 登录成功签发 access + refresh JWT，同时写 httpOnly Cookie（前端也可用 Bearer）。
- 登录失败不区分「邮箱不存在 / 密码错误」，统一 401；锁定返回 423。���
- refresh 用 refresh token 换新 token 对（轮换）。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel

from ontic.api.deps import CurrentAccount, DbConn
from ontic.domain import accounts as acct
from ontic.domain import auth as auth_domain
from ontic.domain.audit import write_audit_log
from ontic.domain.auth import InvalidTokenError, TokenType, decode_token

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: str
    password: str


class RefreshIn(BaseModel):
    refresh_token: str


def _public_account(account: acct.Account) -> dict:
    return {
        "id": account.id,
        "email": account.email,
        "name": account.name,
        "role": account.role.value,
        "status": account.status.value,
    }


def _set_auth_cookies(response: Response, access_token: str, refresh_token: str) -> None:
    response.set_cookie(
        "access_token", access_token, httponly=True, samesite="lax", path="/"
    )
    response.set_cookie(
        "refresh_token", refresh_token, httponly=True, samesite="lax", path="/"
    )


def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie("access_token", path="/")
    response.delete_cookie("refresh_token", path="/")


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED, detail="邮箱或密码错误"
    )


def _locked() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_423_LOCKED, detail="账号已锁定，请稍后再试"
    )


@router.post("/login")
async def login(body: LoginIn, conn: DbConn, response: Response):
    account = await acct.get_account_by_email(conn, body.email)

    # 防枚举：邮箱不存在 / 停用 / 密码错 → 同一条 401 文案；并跑一次 dummy 校验抹平耗时。
    if account is None or account.status != acct.AccountStatus.active:
        acct.verify_dummy_password(body.password)
        raise _unauthorized()
    if acct.is_locked(account):
        await write_audit_log(conn, action="auth.login_locked", account_id=account.id)
        raise _locked()

    if not await acct.verify_account_password(conn, account.id, body.password):
        await acct.register_failed_login(conn, account.id)
        await write_audit_log(conn, action="auth.login_failed", account_id=account.id)
        raise _unauthorized()

    await acct.reset_failed_login(conn, account.id)
    access_token, refresh_token = auth_domain.create_token_pair(account)
    _set_auth_cookies(response, access_token, refresh_token)
    await write_audit_log(conn, action="auth.login", account_id=account.id)
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "account": _public_account(account),
    }


@router.post("/refresh")
async def refresh(body: RefreshIn, conn: DbConn, response: Response):
    try:
        payload = decode_token(body.refresh_token, TokenType.refresh)
    except InvalidTokenError:
        raise _unauthorized() from None
    account = await acct.get_account(conn, payload["sub"])
    if account is None or account.status != acct.AccountStatus.active:
        raise _unauthorized()
    access_token, refresh_token = auth_domain.create_token_pair(account)
    _set_auth_cookies(response, access_token, refresh_token)
    return {"access_token": access_token, "refresh_token": refresh_token}


@router.post("/logout")
async def logout(conn: DbConn, account: CurrentAccount, response: Response):
    _clear_auth_cookies(response)
    await write_audit_log(conn, action="auth.logout", account_id=account.id)
    return {"ok": True}


@router.get("/me")
async def me(conn: DbConn, account: CurrentAccount):
    tenants = await acct.list_account_tenants(conn, account.id)
    return {"account": _public_account(account), "tenants": tenants}
