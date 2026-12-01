"""实体消解：近似重复实体检测 + 保溯源合并。

移植自 semantica 的 DuplicateDetector / EntityMerger。
- 检测：首版用确定性 blocking（归一化 standard_name 分组）；语义相似度去重需向量，后补。
- 合并：把 duplicates 的事实重写到 canonical，合并 extra_properties（canonical 优先），
  写 `term_merges` 审计表，最后删除重复实体。溯源可追：谁被谁在何时吸收。
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime

import aiosqlite

from ontic.domain import entities
from ontic.domain.ontology import ValidationError


def new_id() -> str:
    return uuid.uuid4().hex


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _normalize_name(name: str) -> str:
    """归一化标准名做 blocking：小写 + 非字母数字/中文转空白 + 折叠空白。"""
    return " ".join(re.sub(r"[^\w]+", " ", name.lower(), flags=re.UNICODE).split())


async def detect_duplicates(conn: aiosqlite.Connection, tenant_id: str) -> list[dict]:
    """按归一化标准名分组，返回有多个不同 node_key 的候选重复组。

    每组 `node_keys` 已排序，第一个是 canonical 建议（created_at 最早者）。
    """
    terms = await entities.list_terms(conn, tenant_id)
    groups: dict[str, list] = {}
    for t in terms:
        groups.setdefault(_normalize_name(t.standard_name), []).append(t)

    duplicates: list[dict] = []
    for name, group in groups.items():
        if len(group) < 2:
            continue
        group.sort(key=lambda t: (t.created_at or "", t.node_key))
        duplicates.append(
            {
                "standard_name": name,
                "node_keys": [t.node_key for t in group],
                "term_types": sorted({t.term_type for t in group}),
            }
        )
    return duplicates


async def merge_terms(
    conn: aiosqlite.Connection, tenant_id: str, canonical: str, duplicates: list[str]
) -> dict:
    """把 duplicates 合并进 canonical，返回合并结果。"""
    canonical_term = await entities.get_term(conn, tenant_id, canonical)
    if canonical_term is None:
        raise ValidationError(f"canonical 实体 {canonical!r} 不存在")
    if canonical in duplicates:
        raise ValidationError("canonical 不能出现在 duplicates 里")

    dup_terms = []
    seen: set[str] = set()
    for key in duplicates:
        if key in seen:
            continue
        seen.add(key)
        term = await entities.get_term(conn, tenant_id, key)
        if term is None:
            raise ValidationError(f"待合并实体 {key!r} 不存在")
        dup_terms.append(term)

    merged_props = dict(canonical_term.extra_properties)
    for term in dup_terms:
        # 重写事实：主体与客体都指向 canonical（关系事实）。
        await conn.execute(
            "UPDATE facts SET subject = ? WHERE tenant_id = ? AND subject = ?",
            (canonical, tenant_id, term.node_key),
        )
        await conn.execute(
            "UPDATE facts SET object = ?, object_text = ? WHERE tenant_id = ? AND object_text = ?",
            (_dumps(canonical), canonical, tenant_id, term.node_key),
        )
        # 合并属性：canonical 优先，缺的才从重复实体补。
        for key, value in term.extra_properties.items():
            if key not in merged_props:
                merged_props[key] = value
        # 审计：记录这次吸收。
        await conn.execute(
            "INSERT INTO term_merges (id, tenant_id, merged_from, merged_into, recorded_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (new_id(), tenant_id, term.node_key, canonical, _now_iso()),
        )
        await conn.execute(
            "DELETE FROM terms WHERE tenant_id = ? AND node_key = ?", (tenant_id, term.node_key)
        )

    await conn.execute(
        "UPDATE terms SET extra_properties = ? WHERE tenant_id = ? AND node_key = ?",
        (_dumps(merged_props), tenant_id, canonical),
    )
    await conn.commit()
    return {
        "canonical": canonical,
        "merged": [t.node_key for t in dup_terms],
        "count": len(dup_terms),
    }
