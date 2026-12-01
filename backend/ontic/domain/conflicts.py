"""冲突检测：同一 (subject, predicate) 出现多个不同 object 值 → 标记，不静默覆盖。

移植自 semantica 的 ConflictDetector（value 冲突子集），落到 ontic 的 facts 模型。
确定性：直接在 facts 表上分组，找出值不一致的组合，并附带各自溯源（source）。
只扫断言事实（derived=0）；派生事实由推理引擎维护，不参与冲突。
"""

from __future__ import annotations

import json

import aiosqlite


def _loads(text, default=None):
    try:
        return json.loads(text) if text else default
    except json.JSONDecodeError:
        return default


def _canon(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


async def detect_fact_conflicts(conn: aiosqlite.Connection, tenant_id: str) -> list[dict]:
    """返回事实值冲突列表：同一 (subject, predicate) 有多于一个不同的 object 值。"""
    rows = await conn.execute_fetchall(
        """
        SELECT f.subject, f.predicate, f.object, f.provenance_id,
               p.generated_by, p.attributed_to
        FROM facts f
        LEFT JOIN provenance p ON p.id = f.provenance_id
        WHERE f.tenant_id = ? AND f.derived = 0
        """,
        (tenant_id,),
    )

    groups: dict[tuple[str, str], list[dict]] = {}
    for r in rows:
        groups.setdefault((r["subject"], r["predicate"]), []).append(
            {
                "object": _loads(r["object"]),
                "provenance_id": r["provenance_id"],
                "source": r["attributed_to"] or r["generated_by"],
            }
        )

    conflicts: list[dict] = []
    for (subject, predicate), items in groups.items():
        by_value: dict[str, dict] = {}
        for item in items:
            by_value.setdefault(_canon(item["object"]), item)
        if len(by_value) > 1:
            conflicts.append(
                {"subject": subject, "predicate": predicate, "values": list(by_value.values())}
            )
    return conflicts
