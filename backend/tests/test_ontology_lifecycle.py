"""草稿-确认生命周期：检出幂等、确认提升、数据影响分析。"""

from __future__ import annotations

import pytest

from ontic.domain import ontology as onto
from ontic.domain import ontology_lifecycle as lifecycle


async def _seed_confirmed(conn, tenant_id: str):
    """直接造一份已确认 schema：实体类型 Person、关系类型 KNOWS、一条约束。"""
    await onto.create_term_type(
        conn,
        onto.TermType(
            tenant_id=tenant_id, value="Person", status=onto.LifecycleStatus.confirmed
        ),
    )
    await onto.create_relation_type(
        conn,
        onto.RelationType(
            tenant_id=tenant_id, relation_type="KNOWS", status=onto.LifecycleStatus.confirmed
        ),
    )
    await onto.create_constraint(
        conn,
        onto.Constraint(
            tenant_id=tenant_id, subject_term_type="Person", relation_type="KNOWS",
            object_term_type="Person", status=onto.LifecycleStatus.confirmed,
        ),
    )
    # 上面 create_* 会强制写 draft，直接改回 confirmed 模拟「已确认」终态。
    await conn.execute(
        "UPDATE ontology_term_types SET status='confirmed' WHERE tenant_id=?", (tenant_id,)
    )
    await conn.execute(
        "UPDATE tenant_relation_types SET status='confirmed' WHERE tenant_id=?", (tenant_id,)
    )
    await conn.execute(
        "UPDATE term_type_relation_allowlist SET status='confirmed' WHERE tenant_id=?", (tenant_id,)
    )
    await conn.commit()


@pytest.mark.asyncio
async def test_checkout_copies_confirmed_to_draft(conn):
    tenant = "t1"
    await _seed_confirmed(conn, tenant)

    await lifecycle.checkout_draft(conn, tenant)

    draft_types = await onto.list_term_types(conn, tenant, status="draft")
    draft_rels = await onto.list_relation_types(conn, tenant, status="draft")
    assert [t.value for t in draft_types] == ["Person"]
    assert [r.relation_type for r in draft_rels] == ["KNOWS"]


@pytest.mark.asyncio
async def test_checkout_idempotent_does_not_restore_deleted_draft(conn):
    tenant = "t2"
    await _seed_confirmed(conn, tenant)
    await lifecycle.checkout_draft(conn, tenant)

    # 用户删空草稿后再次 checkout，不应把已确认版本悄悄复制回来。
    await onto.delete_term_type(conn, tenant, "Person")
    await onto.delete_relation_type(conn, tenant, "KNOWS")
    await lifecycle.checkout_draft(conn, tenant)

    assert await onto.list_term_types(conn, tenant, status="draft") == []
    assert await onto.list_relation_types(conn, tenant, status="draft") == []


@pytest.mark.asyncio
async def test_confirm_promotes_and_clears_draft(conn):
    tenant = "t3"
    await _seed_confirmed(conn, tenant)
    await lifecycle.checkout_draft(conn, tenant)
    # 在草稿上新增一个类型。
    await onto.create_term_type(
        conn, onto.TermType(tenant_id=tenant, value="Organization")
    )

    promoted = await lifecycle.confirm_ontology(conn, tenant, actor="alice")

    assert promoted["term_types"] == 2  # Person + Organization
    assert await onto.list_term_types(conn, tenant, status="draft") == []
    confirmed = [t.value for t in await onto.list_term_types(conn, tenant, status="confirmed")]
    assert set(confirmed) == {"Person", "Organization"}


@pytest.mark.asyncio
async def test_confirm_idempotent_when_no_draft(conn):
    tenant = "t4"
    await _seed_confirmed(conn, tenant)

    promoted = await lifecycle.confirm_ontology(conn, tenant, actor="alice")

    assert promoted == {"term_types": 0, "relation_types": 0, "constraints": 0, "actions": 0}
    # 已确认版本原样保留。
    assert len(await onto.list_term_types(conn, tenant, status="confirmed")) == 1


@pytest.mark.asyncio
async def test_data_impact_reports_orphaned_terms(conn):
    from ontic.domain.entities import Term, upsert_term

    tenant = "t5"
    await _seed_confirmed(conn, tenant)
    # 已确认版本里有 Person，落两条 Person 实体。
    await upsert_term(conn, Term(tenant_id=tenant, standard_name="Alice", term_type="Person"))
    await upsert_term(conn, Term(tenant_id=tenant, standard_name="Bob", term_type="Person"))

    # 检出并删掉 Person（本次确认会下掉 Person）。
    await lifecycle.checkout_draft(conn, tenant)
    await onto.delete_term_type(conn, tenant, "Person")

    impact = await lifecycle.compute_data_impact(conn, tenant)
    assert impact["removed_term_types"] == ["Person"]
    assert impact["orphaned_terms_by_type"] == {"Person": 2}
    assert impact["total_orphaned_terms"] == 2
