"""实体消解：近似重复检测 + 保溯源合并。"""

from __future__ import annotations

import pytest

from ontic.domain import ontology as onto
from ontic.domain.entities import Fact, Term, get_term, list_facts, upsert_term, write_fact
from ontic.domain.ontology import ValidationError
from ontic.domain.resolution import detect_duplicates, merge_terms


async def _confirm_type(conn, tenant: str, value: str, extra_fields: dict | None = None) -> None:
    await onto.create_term_type(
        conn, onto.TermType(tenant_id=tenant, value=value, extra_fields=extra_fields or {})
    )
    await conn.execute(
        "UPDATE ontology_term_types SET status='confirmed' WHERE tenant_id=? AND value=?",
        (tenant, value),
    )
    await conn.commit()


async def _confirm_relation(conn, tenant: str, relation: str) -> None:
    await onto.create_relation_type(
        conn, onto.RelationType(tenant_id=tenant, relation_type=relation)
    )
    await conn.execute(
        "UPDATE tenant_relation_types SET status='confirmed' WHERE tenant_id=? AND relation_type=?",
        (tenant, relation),
    )
    await conn.commit()


@pytest.mark.asyncio
async def test_detect_duplicates_by_normalized_name(conn):
    tenant = "t1"
    await _confirm_type(conn, tenant, "Org")
    await upsert_term(conn, Term(tenant_id=tenant, node_key="k1", standard_name="Acme Corp",
                                 term_type="Org"))
    await upsert_term(conn, Term(tenant_id=tenant, node_key="k2", standard_name="acme corp.",
                                 term_type="Org"))
    await upsert_term(conn, Term(tenant_id=tenant, node_key="k3", standard_name="Globex",
                                 term_type="Org"))

    dups = await detect_duplicates(conn, tenant)
    assert len(dups) == 1
    assert set(dups[0]["node_keys"]) == {"k1", "k2"}


@pytest.mark.asyncio
async def test_merge_rewrites_facts_and_merges_properties(conn):
    tenant = "t2"
    await _confirm_type(conn, tenant, "Org", extra_fields={"founded": "integer"})
    await _confirm_type(conn, tenant, "Person")
    await _confirm_relation(conn, tenant, "WORKS_FOR")

    await upsert_term(conn, Term(tenant_id=tenant, node_key="acme", standard_name="Acme Corp",
                                 term_type="Org"))
    await upsert_term(conn, Term(tenant_id=tenant, node_key="acme-corp",
                                 standard_name="Acme Corporation", term_type="Org",
                                 extra_properties={"founded": 2012}))
    await upsert_term(conn, Term(tenant_id=tenant, node_key="alice", standard_name="Alice",
                                 term_type="Person"))
    await write_fact(conn, Fact(tenant_id=tenant, subject="alice", predicate="WORKS_FOR",
                                object="acme-corp"))

    result = await merge_terms(conn, tenant, "acme", ["acme-corp"])
    assert result == {"canonical": "acme", "merged": ["acme-corp"], "count": 1}

    # 重复实体被删除，属性合并进 canonical。
    assert await get_term(conn, tenant, "acme-corp") is None
    acme = await get_term(conn, tenant, "acme")
    assert acme.extra_properties.get("founded") == 2012

    # 关系事实重写：alice WORKS_FOR acme。
    facts = await list_facts(conn, tenant, subject="alice")
    assert [f.object for f in facts] == ["acme"]

    # 审计表记录合并。
    cursor = await conn.execute(
        "SELECT merged_from, merged_into FROM term_merges WHERE tenant_id=?", (tenant,)
    )
    row = await cursor.fetchone()
    assert row["merged_from"] == "acme-corp"
    assert row["merged_into"] == "acme"


@pytest.mark.asyncio
async def test_merge_rejects_missing_canonical(conn):
    tenant = "t3"
    await _confirm_type(conn, tenant, "Org")
    await upsert_term(conn, Term(tenant_id=tenant, node_key="k1", standard_name="Acme",
                                 term_type="Org"))
    with pytest.raises(ValidationError):
        await merge_terms(conn, tenant, "ghost", ["k1"])


@pytest.mark.asyncio
async def test_merge_rejects_canonical_in_duplicates(conn):
    tenant = "t4"
    await _confirm_type(conn, tenant, "Org")
    await upsert_term(conn, Term(tenant_id=tenant, node_key="k1", standard_name="Acme",
                                 term_type="Org"))
    with pytest.raises(ValidationError):
        await merge_terms(conn, tenant, "k1", ["k1"])
