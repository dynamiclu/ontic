"""应用（App）与会话/消息：数据层模型 + CRUD。

- 应用是租户下可分享、可对话的问答单元；`share_slug` + `share_enabled` 开启匿名只读访问。
- 会话是一次连续多轮对话；消息按游标翻页（`created_at` 倒序，`before` 取更旧）。
- `agent_runs` 是一次 Agent loop 执行轨迹（兼运行日志）；`app_usage_events` 是聚合事件。
"""

from __future__ import annotations

import json
import secrets
import uuid
from datetime import UTC, datetime

import aiosqlite
from pydantic import BaseModel, Field


def new_id() -> str:
    return uuid.uuid4().hex


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _loads(text: str | None, default):
    if text is None:
        return default
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return default


class App(BaseModel):
    id: str = Field(default_factory=new_id)
    tenant_id: str
    name: str
    description: str = ""
    system_prompt: str = ""
    # pydantic v2 保留 model_config 作模型配置名；字段用 model_cfg + alias 保持 wire 名。
    model_cfg: dict = Field(default_factory=dict, alias="model_config")
    tools: list = Field(default_factory=list)
    knowledge_scope: dict = Field(default_factory=dict)
    visibility: str = "private"
    share_slug: str | None = None
    share_enabled: bool = False
    share_expires_at: str | None = None
    created_by: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class ChatSession(BaseModel):
    id: str = Field(default_factory=new_id)
    app_id: str
    tenant_id: str
    account_id: str | None = None
    title: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class ChatMessage(BaseModel):
    id: str = Field(default_factory=new_id)
    session_id: str
    run_id: str | None = None
    app_id: str
    tenant_id: str
    role: str  # user / assistant / tool
    content_type: str = "text"
    content: str
    meta: dict = Field(default_factory=dict)
    tokens: int | None = None
    created_at: str | None = None


# ---- 应用 CRUD ----


async def create_app(conn: aiosqlite.Connection, app: App) -> App:
    app.created_at = app.updated_at = now_iso()
    await conn.execute(
        """
        INSERT INTO apps (id, tenant_id, name, description, system_prompt, model_config,
                          tools, knowledge_scope, visibility, share_slug, share_enabled,
                          created_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            app.id, app.tenant_id, app.name, app.description, app.system_prompt,
            _dumps(app.model_cfg), _dumps(app.tools), _dumps(app.knowledge_scope),
            app.visibility, app.share_slug, int(app.share_enabled),
            app.created_by, app.created_at, app.updated_at,
        ),
    )
    await conn.commit()
    return app


async def get_app(conn: aiosqlite.Connection, tenant_id: str, app_id: str) -> App | None:
    cursor = await conn.execute(
        "SELECT * FROM apps WHERE id = ? AND tenant_id = ?", (app_id, tenant_id)
    )
    r = await cursor.fetchone()
    return _row_to_app(r) if r is not None else None


async def get_app_by_slug(conn: aiosqlite.Connection, slug: str) -> App | None:
    cursor = await conn.execute(
        "SELECT * FROM apps WHERE share_slug = ? AND share_enabled = 1", (slug,)
    )
    r = await cursor.fetchone()
    if r is None:
        return None
    app = _row_to_app(r)
    # 分享链接过期即失效。
    if app.share_expires_at:
        try:
            if datetime.fromisoformat(app.share_expires_at) <= datetime.now(UTC):
                return None
        except ValueError:
            return None
    return app


async def list_apps(conn: aiosqlite.Connection, tenant_id: str) -> list[App]:
    rows = await conn.execute_fetchall(
        "SELECT * FROM apps WHERE tenant_id = ? ORDER BY created_at DESC", (tenant_id,)
    )
    return [_row_to_app(r) for r in rows]


async def update_app(
    conn: aiosqlite.Connection, tenant_id: str, app_id: str, **fields
) -> App | None:
    app = await get_app(conn, tenant_id, app_id)
    if app is None:
        return None
    allowed = {
        "name", "description", "system_prompt", "model_config", "tools",
        "knowledge_scope", "visibility",
    }
    updates: dict = {}
    for key, value in fields.items():
        if key in allowed and value is not None:
            updates[key] = (
                _dumps(value) if key in ("model_config", "tools", "knowledge_scope") else value
            )
    if updates:
        updates["updated_at"] = now_iso()
        assignments = ", ".join(f"{k} = ?" for k in updates)
        await conn.execute(
            f"UPDATE apps SET {assignments} WHERE id = ? AND tenant_id = ?",
            (*updates.values(), app_id, tenant_id),
        )
        await conn.commit()
    return await get_app(conn, tenant_id, app_id)


async def delete_app(conn: aiosqlite.Connection, tenant_id: str, app_id: str) -> bool:
    app = await get_app(conn, tenant_id, app_id)
    if app is None:
        return False
    # 级联清理关联数据：消息 / 会话 / 运行日志 / 用量事件。
    await conn.execute("DELETE FROM chat_messages WHERE app_id = ?", (app_id,))
    await conn.execute("DELETE FROM chat_sessions WHERE app_id = ?", (app_id,))
    await conn.execute("DELETE FROM agent_runs WHERE app_id = ?", (app_id,))
    await conn.execute("DELETE FROM app_usage_events WHERE app_id = ?", (app_id,))
    await conn.execute("DELETE FROM apps WHERE id = ? AND tenant_id = ?", (app_id, tenant_id))
    await conn.commit()
    return True


async def enable_share(
    conn: aiosqlite.Connection, tenant_id: str, app_id: str,
    *, expires_at: str | None = None,
) -> App | None:
    app = await get_app(conn, tenant_id, app_id)
    if app is None:
        return None
    slug = app.share_slug or secrets.token_urlsafe(8)
    await conn.execute(
        "UPDATE apps SET share_slug = ?, share_enabled = 1, share_expires_at = ?, "
        "updated_at = ? WHERE id = ?",
        (slug, expires_at, now_iso(), app_id),
    )
    await conn.commit()
    return await get_app(conn, tenant_id, app_id)


async def disable_share(
    conn: aiosqlite.Connection, tenant_id: str, app_id: str
) -> App | None:
    app = await get_app(conn, tenant_id, app_id)
    if app is None:
        return None
    await conn.execute(
        "UPDATE apps SET share_enabled = 0, updated_at = ? WHERE id = ? AND tenant_id = ?",
        (now_iso(), app_id, tenant_id),
    )
    await conn.commit()
    return await get_app(conn, tenant_id, app_id)


# ---- 会话 ----


async def create_session(
    conn: aiosqlite.Connection, *, app_id: str, tenant_id: str,
    account_id: str | None = None, title: str | None = None,
) -> ChatSession:
    session = ChatSession(app_id=app_id, tenant_id=tenant_id, account_id=account_id, title=title)
    session.created_at = session.updated_at = now_iso()
    await conn.execute(
        """
        INSERT INTO chat_sessions (id, app_id, tenant_id, account_id, title, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (session.id, app_id, tenant_id, account_id, title, session.created_at, session.updated_at),
    )
    await conn.commit()
    return session


async def list_sessions(
    conn: aiosqlite.Connection, tenant_id: str, app_id: str
) -> list[ChatSession]:
    rows = await conn.execute_fetchall(
        "SELECT * FROM chat_sessions WHERE tenant_id = ? AND app_id = ? ORDER BY updated_at DESC",
        (tenant_id, app_id),
    )
    return [_row_to_session(r) for r in rows]


async def get_session(
    conn: aiosqlite.Connection, tenant_id: str, session_id: str
) -> ChatSession | None:
    cursor = await conn.execute(
        "SELECT * FROM chat_sessions WHERE id = ? AND tenant_id = ?", (session_id, tenant_id)
    )
    r = await cursor.fetchone()
    return _row_to_session(r) if r is not None else None


# ---- 消息 ----


async def add_message(conn: aiosqlite.Connection, msg: ChatMessage) -> ChatMessage:
    msg.created_at = now_iso()
    await conn.execute(
        """
        INSERT INTO chat_messages (id, session_id, run_id, app_id, tenant_id, role,
                                   content_type, content, meta, tokens, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            msg.id, msg.session_id, msg.run_id, msg.app_id, msg.tenant_id, msg.role,
            msg.content_type, msg.content, _dumps(msg.meta), msg.tokens, msg.created_at,
        ),
    )
    await conn.commit()
    # 顺带推进会话 updated_at。
    await conn.execute(
        "UPDATE chat_sessions SET updated_at = ? WHERE id = ?", (msg.created_at, msg.session_id)
    )
    await conn.commit()
    return msg


async def list_messages(
    conn: aiosqlite.Connection, tenant_id: str, session_id: str,
    *, before: str | None = None, limit: int = 20,
) -> dict:
    """游标翻页：按 created_at 倒序取 limit 条；before 给定时取更旧的消息。"""
    if before:
        rows = await conn.execute_fetchall(
            "SELECT * FROM chat_messages WHERE tenant_id = ? AND session_id = ? "
            "AND created_at < ? ORDER BY created_at DESC LIMIT ?",
            (tenant_id, session_id, before, limit + 1),
        )
    else:
        rows = await conn.execute_fetchall(
            "SELECT * FROM chat_messages WHERE tenant_id = ? AND session_id = ? "
            "ORDER BY created_at DESC LIMIT ?",
            (tenant_id, session_id, limit + 1),
        )
    has_more = len(rows) > limit
    rows = rows[:limit]
    messages = [_row_to_message(r) for r in rows]
    next_cursor = messages[-1].created_at if has_more and messages else None
    return {"messages": [m.model_dump() for m in reversed(messages)], "next_cursor": next_cursor}


# ---- 运行日志 / 用量 ----


async def create_run(
    conn: aiosqlite.Connection, *, app_id: str, session_id: str, tenant_id: str,
    account_id: str | None, input: dict, status: str,
) -> str:
    run_id = new_id()
    await conn.execute(
        """
        INSERT INTO agent_runs (id, app_id, session_id, tenant_id, account_id, input, steps,
                                output, status, token_usage, error, started_at)
        VALUES (?, ?, ?, ?, ?, ?, '[]', NULL, ?, '{}', NULL, ?)
        """,
        (run_id, app_id, session_id, tenant_id, account_id, _dumps(input), status, now_iso()),
    )
    await conn.commit()
    return run_id


async def finish_run(
    conn: aiosqlite.Connection, run_id: str, *, output: str, steps: list,
    status: str, latency_ms: int | None = None, error: str | None = None,
) -> None:
    await conn.execute(
        "UPDATE agent_runs SET output = ?, steps = ?, status = ?, latency_ms = ?, error = ?, "
        "finished_at = ? WHERE id = ?",
        (output, _dumps(steps), status, latency_ms, error, now_iso(), run_id),
    )
    await conn.commit()


async def list_runs(conn: aiosqlite.Connection, tenant_id: str, app_id: str) -> list[dict]:
    rows = await conn.execute_fetchall(
        "SELECT * FROM agent_runs WHERE tenant_id = ? AND app_id = ? "
        "ORDER BY started_at DESC LIMIT 200",
        (tenant_id, app_id),
    )
    return [_row_to_run(r) for r in rows]


def _row_to_app(r: aiosqlite.Row) -> App:
    return App(
        id=r["id"], tenant_id=r["tenant_id"], name=r["name"], description=r["description"],
        system_prompt=r["system_prompt"], model_cfg=_loads(r["model_config"], {}),
        tools=_loads(r["tools"], []), knowledge_scope=_loads(r["knowledge_scope"], {}),
        visibility=r["visibility"], share_slug=r["share_slug"],
        share_enabled=bool(r["share_enabled"]),
        share_expires_at=r["share_expires_at"] if "share_expires_at" in r.keys() else None,
        created_by=r["created_by"], created_at=r["created_at"], updated_at=r["updated_at"],
    )


def _row_to_session(r: aiosqlite.Row) -> ChatSession:
    return ChatSession(
        id=r["id"], app_id=r["app_id"], tenant_id=r["tenant_id"], account_id=r["account_id"],
        title=r["title"], created_at=r["created_at"], updated_at=r["updated_at"],
    )


def _row_to_message(r: aiosqlite.Row) -> ChatMessage:
    return ChatMessage(
        id=r["id"], session_id=r["session_id"], run_id=r["run_id"], app_id=r["app_id"],
        tenant_id=r["tenant_id"], role=r["role"], content_type=r["content_type"],
        content=r["content"], meta=_loads(r["meta"], {}), tokens=r["tokens"],
        created_at=r["created_at"],
    )


def _row_to_run(r: aiosqlite.Row) -> dict:
    return {
        "id": r["id"], "app_id": r["app_id"], "session_id": r["session_id"],
        "tenant_id": r["tenant_id"], "account_id": r["account_id"],
        "input": _loads(r["input"], {}), "steps": _loads(r["steps"], []),
        "output": r["output"], "status": r["status"], "latency_ms": r["latency_ms"],
        "token_usage": _loads(r["token_usage"], {}), "error": r["error"],
        "started_at": r["started_at"], "finished_at": r["finished_at"],
    }
