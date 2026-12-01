"""账号（Account）与租户绑定：模型 + 认证无关的领域逻辑。

设计要点（继承 REQUIREMENTS-APP-ACCOUNT §2）：
- 密码用 argon2id 哈希，绝不明文/弱哈希落库。
- 登录失败**不区分「邮箱不存在 / 密码错误」**（防枚举），统一返回同一条错误。
- 连续失败 N 次锁定一段时间；成功登录后清零。
- `role` 二值：`admin`（全局，可管所有租户）/ `user`（仅 `account_tenants` 里的租户）。
- 停用/删除账号不物理删除其租户数据（保留审计可追溯）。
"""

from __future__ import annotations

import enum
import uuid
from datetime import UTC, datetime, timedelta

import aiosqlite
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from pydantic import BaseModel

from ontic.config import get_settings

_password_hasher = PasswordHasher()

# 对不存在的邮箱也跑一次 argon2 校验，抹平「邮箱不存在 vs 密码错误」的耗时差（防计时枚举）。
_DUMMY_HASH = PasswordHasher().hash("dummy-password-for-timing-equalization")


def new_id() -> str:
    return uuid.uuid4().hex


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


class AccountRole(enum.StrEnum):
    admin = "admin"
    user = "user"


class AccountStatus(enum.StrEnum):
    active = "active"
    disabled = "disabled"


class Account(BaseModel):
    id: str
    email: str
    name: str
    role: AccountRole = AccountRole.user
    status: AccountStatus = AccountStatus.active
    failed_attempts: int = 0
    locked_until: str | None = None
    created_at: str | None = None
    updated_at: str | None = None

    @property
    def is_admin(self) -> bool:
        return self.role == AccountRole.admin


class InvalidCredentialsError(ValueError):
    """邮箱或密码错误（不区分具体是哪一项，防枚举）。"""


class AccountLockedError(ValueError):
    """账号因连续失败被暂时锁定。"""


class AccountDisabledError(ValueError):
    """账号被停用。"""


class PasswordPolicyError(ValueError):
    """密码不满足策略。"""


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def verify_dummy_password(password: str) -> None:
    """对不存在的邮箱也跑一次 argon2 校验，抹平时间差（防枚举）。结果丢弃。"""
    verify_password(_DUMMY_HASH, password)


async def verify_account_password(
    conn: aiosqlite.Connection, account_id: str, password: str
) -> bool:
    """按账号 id 从库读 hash 并校验。hash 不暴露在 Account 模型上，只在认证时临时读取。"""
    cursor = await conn.execute(
        "SELECT password_hash FROM accounts WHERE id = ?", (account_id,)
    )
    r = await cursor.fetchone()
    if r is None:
        return False
    return verify_password(r["password_hash"], password)


def validate_password_strength(password: str) -> None:
    """密码策略：最小长度。复杂度可后续扩展。"""
    if len(password) < get_settings().auth_password_min_length:
        raise PasswordPolicyError(
            f"密码长度至少 {get_settings().auth_password_min_length} 位"
        )


def _locked_until(now: datetime, seconds: int) -> str:
    return (now + timedelta(seconds=seconds)).isoformat()


async def create_account(
    conn: aiosqlite.Connection,
    *,
    email: str,
    password: str,
    name: str,
    role: AccountRole = AccountRole.user,
) -> Account:
    """创建账号。email 冲突抛 `sqlite3.IntegrityError` 由调用方转成 409。"""
    validate_password_strength(password)
    account = Account(
        id=new_id(),
        email=email.lower(),
        name=name,
        role=role,
        created_at=now_iso(),
        updated_at=now_iso(),
    )
    await conn.execute(
        """
        INSERT INTO accounts (id, email, password_hash, name, role, status,
                              failed_attempts, locked_until, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, 0, NULL, ?, ?)
        """,
        (
            account.id,
            account.email,
            hash_password(password),
            account.name,
            account.role.value,
            account.status.value,
            account.created_at,
            account.updated_at,
        ),
    )
    await conn.commit()
    return account


async def get_account_by_email(conn: aiosqlite.Connection, email: str) -> Account | None:
    cursor = await conn.execute(
        "SELECT * FROM accounts WHERE email = ?", (email.lower(),)
    )
    r = await cursor.fetchone()
    return _row_to_account(r) if r is not None else None


async def get_account(conn: aiosqlite.Connection, account_id: str) -> Account | None:
    cursor = await conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,))
    r = await cursor.fetchone()
    return _row_to_account(r) if r is not None else None


async def list_accounts(conn: aiosqlite.Connection) -> list[Account]:
    rows = await conn.execute_fetchall("SELECT * FROM accounts ORDER BY created_at")
    return [_row_to_account(r) for r in rows]


async def update_account(
    conn: aiosqlite.Connection, account_id: str, **fields
) -> Account | None:
    """更新 role/status/name。返回 None 表示账号不存在。"""
    account = await get_account(conn, account_id)
    if account is None:
        return None
    updates: dict[str, str] = {}
    for key, value in fields.items():
        if key == "name":
            updates["name"] = value
        elif key == "role":
            updates["role"] = AccountRole(value).value
        elif key == "status":
            updates["status"] = AccountStatus(value).value
    if updates:
        updates["updated_at"] = now_iso()
        assignments = ", ".join(f"{k} = ?" for k in updates)
        await conn.execute(
            f"UPDATE accounts SET {assignments} WHERE id = ?",
            (*updates.values(), account_id),
        )
        await conn.commit()
    return await get_account(conn, account_id)


async def set_password(
    conn: aiosqlite.Connection, account_id: str, password: str
) -> bool:
    """重置密码。返回 False 表示账号不存在。"""
    validate_password_strength(password)
    account = await get_account(conn, account_id)
    if account is None:
        return False
    await conn.execute(
        "UPDATE accounts SET password_hash = ?, failed_attempts = 0, "
        "locked_until = NULL, updated_at = ? WHERE id = ?",
        (hash_password(password), now_iso(), account_id),
    )
    await conn.commit()
    return True


# --- 登录失败计数 / 锁定 ---


async def register_failed_login(conn: aiosqlite.Connection, account_id: str) -> None:
    """登录失败：failed_attempts +1；达到阈值则写入 locked_until 并清零计数。"""
    settings = get_settings()
    account = await get_account(conn, account_id)
    if account is None:
        return
    attempts = account.failed_attempts + 1
    if attempts >= settings.auth_max_failed_attempts:
        locked_until = _locked_until(datetime.now(UTC), settings.auth_lockout_seconds)
        await conn.execute(
            "UPDATE accounts SET failed_attempts = 0, locked_until = ?, updated_at = ? "
            "WHERE id = ?",
            (locked_until, now_iso(), account_id),
        )
    else:
        await conn.execute(
            "UPDATE accounts SET failed_attempts = ?, updated_at = ? WHERE id = ?",
            (attempts, now_iso(), account_id),
        )
    await conn.commit()


async def reset_failed_login(conn: aiosqlite.Connection, account_id: str) -> None:
    await conn.execute(
        "UPDATE accounts SET failed_attempts = 0, locked_until = NULL, updated_at = ? "
        "WHERE id = ?",
        (now_iso(), account_id),
    )
    await conn.commit()


def is_locked(account: Account) -> bool:
    if not account.locked_until:
        return False
    return datetime.fromisoformat(account.locked_until) > datetime.now(UTC)


# --- 租户绑定 / RBAC ---


class TenantMembershipRole(enum.StrEnum):
    owner = "owner"
    member = "member"


async def assign_tenant(
    conn: aiosqlite.Connection, account_id: str, tenant_id: str,
    role: TenantMembershipRole = TenantMembershipRole.member,
) -> None:
    """绑定账号 ↔ 租户（幂等 upsert）。"""
    await conn.execute(
        """
        INSERT INTO account_tenants (account_id, tenant_id, role)
        VALUES (?, ?, ?)
        ON CONFLICT(account_id, tenant_id) DO UPDATE SET role = excluded.role
        """,
        (account_id, tenant_id, role.value),
    )
    await conn.commit()


async def list_account_tenants(conn: aiosqlite.Connection, account_id: str) -> list[str]:
    rows = await conn.execute_fetchall(
        "SELECT tenant_id FROM account_tenants WHERE account_id = ? ORDER BY tenant_id",
        (account_id,),
    )
    return [r["tenant_id"] for r in rows]


async def is_tenant_member(conn: aiosqlite.Connection, account: Account, tenant_id: str) -> bool:
    """admin 全局可访问；user 必须是 account_tenants 里的成员。"""
    if account.is_admin:
        return True
    cursor = await conn.execute(
        "SELECT 1 FROM account_tenants WHERE account_id = ? AND tenant_id = ?",
        (account.id, tenant_id),
    )
    return await cursor.fetchone() is not None


def _row_to_account(r: aiosqlite.Row) -> Account:
    return Account(
        id=r["id"],
        email=r["email"],
        name=r["name"],
        role=r["role"],
        status=r["status"],
        failed_attempts=r["failed_attempts"],
        locked_until=r["locked_until"],
        created_at=r["created_at"],
        updated_at=r["updated_at"],
    )
