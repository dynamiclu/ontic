"""本体草稿-确认生命周期 + 数据影响分析。

语义移植自 customer_rag `ontology_lifecycle.py`（两态、检出状态表、confirm 幂等、
数据影响），按 ontic 的三张本体表收窄：实体类型 / 关系类型 / 约束。词汇表是
常驻查找表，不参与草稿/确认。

要点：
- `checkout_draft` 幂等：用 `ontology_draft_checkout_state` 记录「自上次 confirm 后
  是否检出过」，**不**用「草稿表是否为空」当信号——否则删空草稿会被悄悄撤销。
- `confirm_ontology` 幂等：没有任何草稿行时直接返回，不碰已确认数据。
- 业务数据（`terms`/`facts`）只引用已确认版本；确认前先算好数据影响。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import aiosqlite

from ontic.domain.ontology import list_term_types

ACTION_CONFIRM = "confirm"

# 参与草稿/确认的三张表。confirm 时逐表：先删 confirmed、再把 draft 原地提升为 confirmed。
_LIFECYCLE_TABLES = (
    "ontology_term_types",
    "tenant_relation_types",
    "term_type_relation_allowlist",
    "action_types",
)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


async def _has_any_row(
    conn: aiosqlite.Connection, table: str, tenant_id: str, status: str
) -> bool:
    cursor = await conn.execute(
        f"SELECT 1 FROM {table} WHERE tenant_id = ? AND status = ? LIMIT 1",
        (tenant_id, status),
    )
    return await cursor.fetchone() is not None


async def _has_checked_out_since_last_confirm(
    conn: aiosqlite.Connection, tenant_id: str
) -> bool:
    cursor = await conn.execute(
        "SELECT 1 FROM ontology_draft_checkout_state WHERE tenant_id = ?", (tenant_id,)
    )
    return await cursor.fetchone() is not None


async def _write_change_log(
    conn: aiosqlite.Connection,
    tenant_id: str,
    *,
    action: str,
    detail: dict,
    actor: str | None,
) -> None:
    await conn.execute(
        "INSERT INTO ontology_change_log (tenant_id, action, detail, actor, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (tenant_id, action, json.dumps(detail, ensure_ascii=False), actor, _now_iso()),
    )


async def checkout_draft(conn: aiosqlite.Connection, tenant_id: str) -> None:
    """检出一份可编辑草稿：如果自上次 confirm 起已经检出过，什么都不做；否则从已确认
    版本复制一份新草稿（各表分别判空，只有「已确认有、草稿空」时才复制）。全新租户没有
    已确认版本，草稿保持为空。

    INSERT OR IGNORE：复制天生幂等，行已在就该跳过，不需要加锁串行化。
    """
    if await _has_checked_out_since_last_confirm(conn, tenant_id):
        return

    # 关系类型：confirmed -> draft（无 confirmed 则留空，ontic 不播种默认关系类型）。
    if not await _has_any_row(conn, "tenant_relation_types", tenant_id, "draft"):
        if await _has_any_row(conn, "tenant_relation_types", tenant_id, "confirmed"):
            await conn.execute(
                "INSERT OR IGNORE INTO tenant_relation_types "
                "(tenant_id, relation_type, example_phrase, status, updated_at) "
                "SELECT tenant_id, relation_type, example_phrase, 'draft', ? "
                "FROM tenant_relation_types WHERE tenant_id = ? AND status = 'confirmed'",
                (_now_iso(), tenant_id),
            )

    # 约束：confirmed -> draft。
    if not await _has_any_row(conn, "term_type_relation_allowlist", tenant_id, "draft"):
        if await _has_any_row(conn, "term_type_relation_allowlist", tenant_id, "confirmed"):
            await conn.execute(
                "INSERT OR IGNORE INTO term_type_relation_allowlist "
                "(tenant_id, subject_term_type, relation_type, object_term_type, status) "
                "SELECT tenant_id, subject_term_type, relation_type, object_term_type, 'draft' "
                "FROM term_type_relation_allowlist WHERE tenant_id = ? AND status = 'confirmed'",
                (tenant_id,),
            )

    # 实体类型：confirmed -> draft。
    if not await _has_any_row(conn, "ontology_term_types", tenant_id, "draft"):
        if await _has_any_row(conn, "ontology_term_types", tenant_id, "confirmed"):
            await conn.execute(
                "INSERT OR IGNORE INTO ontology_term_types "
                "(tenant_id, value, extra_fields, node_key_template, description, "
                "status, updated_at) "
                "SELECT tenant_id, value, extra_fields, node_key_template, description, 'draft', ? "
                "FROM ontology_term_types WHERE tenant_id = ? AND status = 'confirmed'",
                (_now_iso(), tenant_id),
            )

    # 动作类型：confirmed -> draft。
    if not await _has_any_row(conn, "action_types", tenant_id, "draft"):
        if await _has_any_row(conn, "action_types", tenant_id, "confirmed"):
            await conn.execute(
                "INSERT OR IGNORE INTO action_types "
                "(tenant_id, name, status, description, parameters, result_type, "
                "implementation, validations, created_at, updated_at) "
                "SELECT tenant_id, name, 'draft', description, parameters, result_type, "
                "implementation, validations, ?, ? "
                "FROM action_types WHERE tenant_id = ? AND status = 'confirmed'",
                (_now_iso(), _now_iso(), tenant_id),
            )

    await conn.execute(
        "INSERT OR IGNORE INTO ontology_draft_checkout_state (tenant_id) VALUES (?)", (tenant_id,)
    )
    await conn.commit()


async def _count_draft_rows(conn: aiosqlite.Connection, tenant_id: str) -> dict[str, int]:
    """三张草稿表各有多少行。必须在提升之前调用——提升后 status 已不是 draft。"""
    counts: dict[str, int] = {}
    for table, key in (
        ("ontology_term_types", "term_types"),
        ("tenant_relation_types", "relation_types"),
        ("term_type_relation_allowlist", "constraints"),
        ("action_types", "actions"),
    ):
        cursor = await conn.execute(
            f"SELECT COUNT(*) FROM {table} WHERE tenant_id = ? AND status = 'draft'",
            (tenant_id,),
        )
        counts[key] = (await cursor.fetchone())[0]
    return counts


async def confirm_ontology(
    conn: aiosqlite.Connection, tenant_id: str, *, actor: str | None = None
) -> dict[str, int]:
    """把草稿原子性地提升为已确认版本。没有任何草稿行时直接返回空计数（幂等，不碰
    已确认数据）。确认成功后清掉检出状态，让下一轮 checkout 从刚确认的版本重新播种。

    返回提升计数（供调用方记日志 / 回显），本函数内落一条汇总 change log。
    """
    has_draft = (
        await _has_any_row(conn, "tenant_relation_types", tenant_id, "draft")
        or await _has_any_row(conn, "term_type_relation_allowlist", tenant_id, "draft")
        or await _has_any_row(conn, "ontology_term_types", tenant_id, "draft")
        or await _has_any_row(conn, "action_types", tenant_id, "draft")
    )
    if not has_draft:
        return {"term_types": 0, "relation_types": 0, "constraints": 0, "actions": 0}

    promoted = await _count_draft_rows(conn, tenant_id)
    for table in _LIFECYCLE_TABLES:
        # 只处理「有草稿」的表，避免只改动作草稿时误删其它表的已确认数据。
        if not await _has_any_row(conn, table, tenant_id, "draft"):
            continue
        await conn.execute(
            f"DELETE FROM {table} WHERE tenant_id = ? AND status = 'confirmed'", (tenant_id,)
        )
        await conn.execute(
            f"UPDATE {table} SET status = 'confirmed' WHERE tenant_id = ? AND status = 'draft'",
            (tenant_id,),
        )
    await conn.execute(
        "DELETE FROM ontology_draft_checkout_state WHERE tenant_id = ?", (tenant_id,)
    )
    await _write_change_log(conn, tenant_id, action=ACTION_CONFIRM, detail=promoted, actor=actor)
    await conn.commit()
    return promoted


async def is_ontology_confirmed(conn: aiosqlite.Connection, tenant_id: str) -> bool:
    """这个租户**曾经确认过**本体吗。是 ETL/写入的闸门：只问已确认版本。"""
    return await _has_any_row(conn, "ontology_term_types", tenant_id, "confirmed")


async def compute_data_impact(conn: aiosqlite.Connection, tenant_id: str) -> dict:
    """确认前的影响分析：这次确认会下掉哪些实体类型、连带多少实体变孤儿。

    只覆盖「实体类型被移除」这一种会伤害业务数据的情况（P1 范围）；字段/关系/约束
    的差异不影响已落库的实体行，不做破坏性统计。
    """
    confirmed = {t.value for t in await list_term_types(conn, tenant_id, status="confirmed")}
    draft = {t.value for t in await list_term_types(conn, tenant_id, status="draft")}
    removed = sorted(confirmed - draft)

    orphaned: dict[str, int] = {}
    total = 0
    for value in removed:
        cursor = await conn.execute(
            "SELECT COUNT(*) FROM terms WHERE tenant_id = ? AND term_type = ?",
            (tenant_id, value),
        )
        n = (await cursor.fetchone())[0]
        orphaned[value] = n
        total += n
    return {
        "removed_term_types": removed,
        "orphaned_terms_by_type": orphaned,
        "total_orphaned_terms": total,
    }
