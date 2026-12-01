"""冲突检测：同一 (subject, predicate) 多值 → 标记，不静默覆盖。"""

from __future__ import annotations

import pytest

from ontic.domain import ontology as onto
from ontic.domain.conflicts import detect_fact_conflicts
from ontic.domain.entities import Fact, Term, upsert_term, write_fact


async def _seed(conn, tenant: str) -> None:
    await onto.create_term_type(
        conn, onto.TermType(tenant_id=tenant, value="Person",
                            extra_fields={"HAS_AGE": "integer"})
    )
    await conn.execute(
        "UPDATE ontology_term_types SET status='confirmed' WHERE tenant_id=? AND value='Person'",
        (tenant,),
    )
    await conn.commit()
    await upsert_term(conn, Term(tenant_id=tenant, standard_name="Alice", term_type="Person"))


@pytest.mark.asyncio
async def test_detect_fact_conflicts(conn):
    tenant = "t1"
    await _seed(conn, tenant)
    await write_fact(conn, Fact(tenant_id=tenant, subject="Alice", predicate="HAS_AGE",
                                object=30, provenance_id="p1"))
    await write_fact(conn, Fact(tenant_id=tenant, subject="Alice", predicate="HAS_AGE",
                                object=31, provenance_id="p2"))

    conflicts = await detect_fact_conflicts(conn, tenant)
    assert len(conflicts) == 1
    assert conflicts[0]["subject"] == "Alice"
    assert conflicts[0]["predicate"] == "HAS_AGE"
    assert sorted(v["object"] for v in conflicts[0]["values"]) == [30, 31]


@pytest.mark.asyncio
async def test_no_conflict_when_same_value(conn):
    tenant = "t2"
    await _seed(conn, tenant)
    await write_fact(conn, Fact(tenant_id=tenant, subject="Alice", predicate="HAS_AGE",
                                object=30, provenance_id="p1"))
    await write_fact(conn, Fact(tenant_id=tenant, subject="Alice", predicate="HAS_AGE",
                                object=30, provenance_id="p2"))

    assert await detect_fact_conflicts(conn, tenant) == []


@pytest.mark.asyncio
async def test_conflict_ignores_derived_facts(conn):
    tenant = "t3"
    await _seed(conn, tenant)
    await write_fact(conn, Fact(tenant_id=tenant, subject="Alice", predicate="HAS_AGE",
                                object=30, provenance_id="p1"))
    await write_fact(conn, Fact(tenant_id=tenant, subject="Alice", predicate="HAS_AGE",
                                object=31, provenance_id="p2", derived=True))

    # 派生事实不参与冲突检测。
    assert await detect_fact_conflicts(conn, tenant) == []
