"""溯源记录落库（PROV-O 语义）。

每条写操作（实体、事实、推理）落一条 provenance，再由事实/实体的 provenance_id 指回。
这是「为什么」的答案来源，不是事后补的审计日志。
"""

from __future__ import annotations

import json
from datetime import datetime

import aiosqlite

from ontic.provenance.model import ProvenanceRecord


def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _loads(text: str | None, default):
    if text is None:
        return default
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return default


async def insert_provenance(conn: aiosqlite.Connection, record: ProvenanceRecord) -> str:
    await conn.execute(
        """
        INSERT INTO provenance (id, tenant_id, kind, attributed_to, generated_by,
                                derived_from, informed_by, recorded_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            record.id,
            record.tenant_id,
            record.kind.value,
            record.attributed_to,
            record.generated_by,
            _dumps(record.derived_from),
            _dumps(record.informed_by),
            record.recorded_at.isoformat(),
        ),
    )
    await conn.commit()
    return record.id


async def get_provenance(
    conn: aiosqlite.Connection, record_id: str
) -> ProvenanceRecord | None:
    cursor = await conn.execute("SELECT * FROM provenance WHERE id = ?", (record_id,))
    r = await cursor.fetchone()
    if r is None:
        return None
    return _row_to_record(r)


async def list_provenance(
    conn: aiosqlite.Connection, tenant_id: str
) -> list[ProvenanceRecord]:
    rows = await conn.execute_fetchall(
        "SELECT * FROM provenance WHERE tenant_id = ? ORDER BY recorded_at", (tenant_id,)
    )
    return [_row_to_record(r) for r in rows]


def _row_to_record(r: aiosqlite.Row) -> ProvenanceRecord:
    return ProvenanceRecord(
        id=r["id"],
        tenant_id=r["tenant_id"],
        kind=r["kind"],
        attributed_to=r["attributed_to"],
        generated_by=r["generated_by"],
        derived_from=_loads(r["derived_from"], []),
        informed_by=_loads(r["informed_by"], []),
        recorded_at=datetime.fromisoformat(r["recorded_at"]),
    )
