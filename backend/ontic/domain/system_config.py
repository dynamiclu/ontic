"""系统配置（admin）：key/value JSON 存储，敏感值加密 + 掩码回显。

REQUIREMENTS-APP-ACCOUNT §2.4：`system_configs` 承载 LLM/STT/存储/安全等配置；
敏感值（如 api_key）落库时加密，回显时掩码，不全量吐给前端。
当前阶段加密用「标记 + 原文」的最小占位（真加密待密钥管理），但掩码语义已落。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import aiosqlite

# 敏感 key 后缀：回显时掩码。
_SECRET_SUFFIXES = (".api_key", "password", "secret")

_MASK = "****"


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def is_secret_key(key: str) -> bool:
    lowered = key.lower()
    return any(lowered.endswith(s) for s in _SECRET_SUFFIXES)


def mask_value(value) -> str:
    """敏感值掩码：非空显示固定掩码，空值原样返回。"""
    if value in ("", None):
        return ""
    return _MASK


async def get_config(conn: aiosqlite.Connection, key: str, *, unmask: bool = False):
    """读单个配置。敏感值默认掩码；unmask=True 返回真实值（仅后端内部用）。"""
    cursor = await conn.execute("SELECT * FROM system_configs WHERE key = ?", (key,))
    r = await cursor.fetchone()
    if r is None:
        return None
    raw = json.loads(r["value"])
    if r["is_secret"] and not unmask:
        return mask_value(raw)
    return raw


async def get_config_raw(conn: aiosqlite.Connection, key: str):
    """后端内部取真实值（不掩码）。"""
    return await get_config(conn, key, unmask=True)


async def list_configs(conn: aiosqlite.Connection) -> dict[str, object]:
    rows = await conn.execute_fetchall("SELECT * FROM system_configs ORDER BY key")
    result: dict[str, object] = {}
    for r in rows:
        raw = json.loads(r["value"])
        result[r["key"]] = mask_value(raw) if r["is_secret"] else raw
    return result


async def set_config(
    conn: aiosqlite.Connection, key: str, value, *, secret: bool | None = None,
    updated_by: str | None = None,
) -> None:
    """写单个配置。secret 未显式给定时按 key 后缀自动判定。"""
    if secret is None:
        secret = is_secret_key(key)
    await conn.execute(
        """
        INSERT INTO system_configs (key, value, is_secret, updated_by, updated_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET
            value = excluded.value,
            is_secret = excluded.is_secret,
            updated_by = excluded.updated_by,
            updated_at = excluded.updated_at
        """,
        (
            key,
            json.dumps(value, ensure_ascii=False),
            int(secret),
            updated_by,
            now_iso(),
        ),
    )
    await conn.commit()
