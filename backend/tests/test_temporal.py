"""时间旅行：有效时间快照（state_at）+ 时间窗查询。"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from ontic.domain import ontology as onto
from ontic.domain.entities import Fact, Term, upsert_term, write_fact
from ontic.domain.temporal import facts_in_window, state_at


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

    jan = datetime(2020, 1, 1, tzinfo=UTC)
    jun = datetime(2020, 6, 1, tzinfo=UTC)
    await write_fact(conn, Fact(tenant_id=tenant, subject="Alice", predicate="HAS_AGE",
                                object=30, valid_from=jan, valid_to=jun))
    await write_fact(conn, Fact(tenant_id=tenant, subject="Alice", predicate="HAS_AGE",
                                object=31, valid_from=jun, valid_to=None))


@pytest.mark.asyncio
async def test_state_at_returns_active_facts(conn):
    tenant = "t1"
    await _seed(conn, tenant)

    s = await state_at(conn, tenant, "2020-03-01T00:00:00+00:00")
    assert s["fact_count"] == 1
    assert s["facts"][0]["object"] == 30

    s2 = await state_at(conn, tenant, "2020-09-01T00:00:00+00:00")
    assert s2["fact_count"] == 1
    assert s2["facts"][0]["object"] == 31


@pytest.mark.asyncio
async def test_facts_in_window_overlap(conn):
    tenant = "t2"
    await _seed(conn, tenant)
    facts = await facts_in_window(
        conn, tenant, "2020-03-01T00:00:00+00:00", "2020-09-01T00:00:00+00:00"
    )
    # 两条都重叠 [Mar, Sep]。
    assert len(facts) == 2


@pytest.mark.asyncio
async def test_temporal_api(client):
    await client.post(
        "/api/ontology/term-types",
        json={"value": "Person", "extra_fields": {"HAS_AGE": "integer"}},
    )
    await client.post("/api/ontology/confirm")
    await client.post("/api/terms", json={"standard_name": "Alice", "term_type": "Person"})
    await client.post(
        "/api/facts",
        json={
            "subject": "Alice", "predicate": "HAS_AGE", "object": 30,
            "valid_from": "2020-01-01T00:00:00+00:00",
            "valid_to": "2020-06-01T00:00:00+00:00",
        },
    )

    r = await client.get("/api/temporal/state", params={"at": "2020-03-01T00:00:00+00:00"})
    assert r.status_code == 200
    assert r.json()["fact_count"] == 1
