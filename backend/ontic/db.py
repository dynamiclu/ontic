"""数据库连接工厂。

P1 用 aiosqlite + 原生 SQL（沿用 customer_rag 的成熟模式：本地开发机 SQLite-only，
复合主键 + 草稿/确认两态的写操作用显式 SQL 比 ORM 更直白）。生产切 PostgreSQL 时，
这一层是唯一的替换点。

用法：每个请求/操作开一条连接，`ensure_schema` 负责幂等建表。
"""

from __future__ import annotations

import os

import aiosqlite

from ontic.config import get_settings


async def get_conn() -> aiosqlite.Connection:
    path = get_settings().db_path
    if path != ":memory:":
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    conn = await aiosqlite.connect(path)
    conn.row_factory = aiosqlite.Row
    await conn.execute("PRAGMA foreign_keys = ON")
    return conn
