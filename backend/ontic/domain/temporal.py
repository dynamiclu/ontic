"""时间旅行：有效时间快照 + 时间窗查询。

双时态事实的审计查询（见 CONTEXT.md「双时态事实」）：
- `state_at`：截至某时刻（现实时间），哪些事实仍有效——回答「截至 2026-06-01，事实是什么」。
- `facts_in_window`：有效区间与 [start, end] 有重叠的事实。
"""

from __future__ import annotations

from datetime import datetime

import aiosqlite

from ontic.domain import entities


def _active_at(fact: entities.Fact, at: datetime) -> bool:
    if fact.valid_from is not None and fact.valid_from > at:
        return False
    if fact.valid_to is not None and fact.valid_to < at:
        return False
    return True


def _overlaps(fact: entities.Fact, start: datetime, end: datetime) -> bool:
    if fact.valid_to is not None and fact.valid_to < start:
        return False
    if fact.valid_from is not None and fact.valid_from > end:
        return False
    return True


async def state_at(conn: aiosqlite.Connection, tenant_id: str, at: str) -> dict:
    """截至 at 时刻的知识图谱快照：全部实体 + 该时刻仍有效的事实。"""
    at_dt = datetime.fromisoformat(at)
    terms = await entities.list_terms(conn, tenant_id)
    facts = await entities.list_facts(conn, tenant_id)
    active = [f for f in facts if _active_at(f, at_dt)]
    return {
        "at": at,
        "terms": [t.model_dump() for t in terms],
        "facts": [f.model_dump() for f in active],
        "fact_count": len(active),
    }


async def facts_in_window(
    conn: aiosqlite.Connection, tenant_id: str, start: str, end: str
) -> list[entities.Fact]:
    start_dt = datetime.fromisoformat(start)
    end_dt = datetime.fromisoformat(end)
    facts = await entities.list_facts(conn, tenant_id)
    return [f for f in facts if _overlaps(f, start_dt, end_dt)]
