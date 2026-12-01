"""实体与事实：身份键、类型门禁、事实类型保真。"""

from __future__ import annotations

import pytest

from ontic.domain import ontology as onto
from ontic.domain.entities import (
    Fact,
    Term,
    UnknownTermTypeError,
    list_facts,
    upsert_term,
    write_fact,
)


async def _confirm_term_type(conn, tenant_id: str, value: str, extra_fields: dict | None = None):
    await onto.create_term_type(
        conn, onto.TermType(tenant_id=tenant_id, value=value, extra_fields=extra_fields or {})
    )
    await conn.execute(
        "UPDATE ontology_term_types SET status='confirmed' WHERE tenant_id=? AND value=?",
        (tenant_id, value),
    )
    await conn.commit()


@pytest.mark.asyncio
async def test_upsert_term_generates_node_key_from_name(conn):
    tenant = "t1"
    await _confirm_term_type(conn, tenant, "Person")
    node_key = await upsert_term(
        conn, Term(tenant_id=tenant, standard_name="Alice", term_type="Person")
    )
    assert node_key == "Alice"


@pytest.mark.asyncio
async def test_upsert_term_rejects_unconfirmed_term_type(conn):
    tenant = "t2"
    with pytest.raises(UnknownTermTypeError):
        await upsert_term(conn, Term(tenant_id=tenant, standard_name="Alice", term_type="Person"))


@pytest.mark.asyncio
async def test_upsert_term_keeps_source_on_first_write_only(conn):
    tenant = "t3"
    await _confirm_term_type(conn, tenant, "Person")
    await upsert_term(conn, Term(tenant_id=tenant, standard_name="Alice", term_type="Person"))
    # 二次 upsert 改名，source 不覆盖（这里只验证不炸、身份键不变）。
    node_key = await upsert_term(
        conn, Term(tenant_id=tenant, node_key="Alice", standard_name="Alicia", term_type="Person")
    )
    assert node_key == "Alice"


@pytest.mark.asyncio
async def test_write_fact_rejects_missing_subject(conn):
    tenant = "t4"
    await _confirm_term_type(conn, tenant, "Person")
    fact = Fact(tenant_id=tenant, subject="ghost", predicate="HAS_AGE", object=30)
    with pytest.raises(ValueError):
        await write_fact(conn, fact)


@pytest.mark.asyncio
async def test_fact_object_round_trips_type(conn):
    tenant = "t5"
    await _confirm_term_type(
        conn, tenant, "Person", extra_fields={"HAS_AGE": "integer", "HAS_CODE": "string"}
    )
    await upsert_term(conn, Term(tenant_id=tenant, standard_name="Alice", term_type="Person"))

    await write_fact(conn, Fact(tenant_id=tenant, subject="Alice", predicate="HAS_AGE", object=30))
    await write_fact(
        conn, Fact(tenant_id=tenant, subject="Alice", predicate="HAS_CODE", object="A-01")
    )

    facts = {f.predicate: f.object for f in await list_facts(conn, tenant)}
    assert facts["HAS_AGE"] == 30  # int，不是 "30"
    assert facts["HAS_CODE"] == "A-01"
