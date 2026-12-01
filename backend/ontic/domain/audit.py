"""审计日志：所有管理操作落一条 audit_logs，可追溯「谁在何时做了什么」。

与 provenance 的区别：provenance 是**知识数据**的「为什么」来源（实体/事实/推理怎么来），
audit_logs 是**账号管理动作**的痕迹（谁建了账号、改了配置、分了租户）。二者不混用。
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

import aiosqlite


def new_id() -> str:
    return uuid.uuid4().hex


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


async def write_audit_log(
    conn: aiosqlite.Connection,
    *,
    action: str,
    account_id: str | None = None,
    tenant_id: str | None = None,
    detail: dict | None = None,
    ip: str | None = None,
) -> str:
    record_id = new_id()
    await conn.execute(
        """
        INSERT INTO audit_logs (id, tenant_id, account_id, action, detail, ip, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            record_id,
            tenant_id,
            account_id,
            action,
            json.dumps(detail or {}, ensure_ascii=False),
            ip,
            now_iso(),
        ),
    )
    await conn.commit()
    return record_id


async def list_audit_logs(
    conn: aiosqlite.Connection,
    *,
    tenant_id: str | None = None,
    limit: int = 200,
) -> list[dict]:
    """管理端审计日志。tenant_id 为 None 时查全部（仅 admin 可无租户上下文调用）。"""
    if tenant_id is None:
        rows = await conn.execute_fetchall(
            "SELECT * FROM audit_logs ORDER BY created_at DESC LIMIT ?", (limit,)
        )
    else:
        rows = await conn.execute_fetchall(
            "SELECT * FROM audit_logs WHERE tenant_id = ? ORDER BY created_at DESC LIMIT ?",
            (tenant_id, limit),
        )
    return [
        {
            "id": r["id"],
            "tenant_id": r["tenant_id"],
            "account_id": r["account_id"],
            "action": r["action"],
            "detail": json.loads(r["detail"] or "{}"),
            "ip": r["ip"],
            "created_at": r["created_at"],
        }
        for r in rows
    ]
