"""JWT 会话：access（短时效）+ refresh（长时效）。

- 用 HS256 + 配置里的 secret 签发；`type` claim 区分 access/refresh，防止 refresh 被当 access 用。
- `sub` 是 account id；`role` 冗余一份便于快速判断，但真正的角色以库里为准。
- 解码失败一律抛 `InvalidTokenError`，调用方转 401。
"""

from __future__ import annotations

import enum
import time
from datetime import UTC, datetime

import jwt

from ontic.config import get_settings
from ontic.domain.accounts import Account


class TokenType(enum.StrEnum):
    access = "access"
    refresh = "refresh"


class InvalidTokenError(ValueError):
    """token 无效 / 过期 / 被篡改。"""


def _secret() -> str:
    return get_settings().auth_jwt_secret


def _expires_in(token_type: TokenType) -> int:
    settings = get_settings()
    if token_type == TokenType.access:
        return settings.auth_access_expire_seconds
    return settings.auth_refresh_expire_seconds


def create_token(account: Account, token_type: TokenType) -> str:
    now = int(time.time())
    payload = {
        "sub": account.id,
        "role": account.role.value,
        "type": token_type.value,
        "iat": now,
        "exp": now + _expires_in(token_type),
    }
    return jwt.encode(payload, _secret(), algorithm="HS256")


def create_token_pair(account: Account) -> tuple[str, str]:
    return create_token(account, TokenType.access), create_token(account, TokenType.refresh)


def decode_token(token: str, expected_type: TokenType) -> dict:
    """解码并校验类型/过期。失败抛 `InvalidTokenError`。"""
    try:
        payload = jwt.decode(token, _secret(), algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise InvalidTokenError(str(exc)) from exc
    if payload.get("type") != expected_type.value:
        raise InvalidTokenError("token type mismatch")
    if not payload.get("sub"):
        raise InvalidTokenError("missing subject")
    return payload


def now_iso() -> str:
    return datetime.now(UTC).isoformat()
