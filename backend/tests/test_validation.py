"""SHACL 式约束校验：字段约束 + 组合约束在写实体/事实时生效。"""

from __future__ import annotations

import pytest

from ontic.domain import ontology as onto
from ontic.domain.entities import Fact, Term, upsert_term, write_fact
from ontic.domain.validation import ConstraintViolation


async def _confirm_term_type(conn, tenant_id: str, value: str, extra_fields: dict | None = None):
    await onto.create_term_type(
        conn, onto.TermType(tenant_id=tenant_id, value=value, extra_fields=extra_fields or {})
    )
    await conn.execute(
        "UPDATE ontology_term_types SET status='confirmed' WHERE tenant_id=? AND value=?",
        (tenant_id, value),
    )
    await conn.commit()


async def _confirm_relation(conn, tenant_id: str, relation_type: str):
    await onto.create_relation_type(
        conn, onto.RelationType(tenant_id=tenant_id, relation_type=relation_type)
    )
    await conn.execute(
        "UPDATE tenant_relation_types SET status='confirmed' WHERE tenant_id=? AND relation_type=?",
        (tenant_id, relation_type),
    )
    await conn.commit()


@pytest.mark.asyncio
async def test_unknown_field_rejected(conn):
    tenant = "t1"
    await _confirm_term_type(conn, tenant, "Person", extra_fields={"HAS_AGE": "integer"})
    term = Term(tenant_id=tenant, standard_name="Alice", term_type="Person",
                extra_properties={"HAS_NAME": "Alice"})
    with pytest.raises(ConstraintViolation):
        await upsert_term(conn, term)


@pytest.mark.asyncio
async def test_field_wrong_type_rejected(conn):
    tenant = "t2"
    await _confirm_term_type(conn, tenant, "Person", extra_fields={"HAS_AGE": "integer"})
    term = Term(tenant_id=tenant, standard_name="Alice", term_type="Person",
                extra_properties={"HAS_AGE": "thirty"})
    with pytest.raises(ConstraintViolation):
        await upsert_term(conn, term)


@pytest.mark.asyncio
async def test_property_fact_wrong_type_rejected(conn):
    tenant = "t3"
    await _confirm_term_type(conn, tenant, "Person", extra_fields={"HAS_AGE": "integer"})
    await upsert_term(conn, Term(tenant_id=tenant, standard_name="Alice", term_type="Person"))
    with pytest.raises(ConstraintViolation):
        await write_fact(
            conn, Fact(tenant_id=tenant, subject="Alice", predicate="HAS_AGE", object="30")
        )


@pytest.mark.asyncio
async def test_relation_fact_requires_existing_object(conn):
    tenant = "t4"
    await _confirm_term_type(conn, tenant, "Person")
    await _confirm_relation(conn, tenant, "KNOWS")
    await upsert_term(conn, Term(tenant_id=tenant, standard_name="Alice", term_type="Person"))
    with pytest.raises(ConstraintViolation):
        await write_fact(
            conn, Fact(tenant_id=tenant, subject="Alice", predicate="KNOWS", object="ghost")
        )


@pytest.mark.asyncio
async def test_relation_fact_respects_allowlist(conn):
    tenant = "t5"
    await _confirm_term_type(conn, tenant, "Person")
    await _confirm_term_type(conn, tenant, "Organization")
    await _confirm_relation(conn, tenant, "WORKS_FOR")
    # 只允许 Person -[WORKS_FOR]-> Organization。
    await onto.create_constraint(
        conn,
        onto.Constraint(
            tenant_id=tenant, subject_term_type="Person", relation_type="WORKS_FOR",
            object_term_type="Organization",
        ),
    )
    await conn.execute(
        "UPDATE term_type_relation_allowlist SET status='confirmed' WHERE tenant_id=?", (tenant,)
    )
    await conn.commit()
    await upsert_term(conn, Term(tenant_id=tenant, standard_name="Alice", term_type="Person"))
    await upsert_term(conn, Term(tenant_id=tenant, standard_name="Acme", term_type="Organization"))
    await upsert_term(conn, Term(tenant_id=tenant, standard_name="Bob", term_type="Person"))

    # 允许组合通过。
    await write_fact(
        conn, Fact(tenant_id=tenant, subject="Alice", predicate="WORKS_FOR", object="Acme")
    )
    # Person -> Person 不在 allowlist 内，拒绝。
    with pytest.raises(ConstraintViolation):
        await write_fact(
            conn, Fact(tenant_id=tenant, subject="Alice", predicate="WORKS_FOR", object="Bob")
        )


@pytest.mark.asyncio
async def test_relation_fact_without_declared_constraint_is_open(conn):
    tenant = "t6"
    await _confirm_term_type(conn, tenant, "Person")
    await _confirm_relation(conn, tenant, "KNOWS")
    await upsert_term(conn, Term(tenant_id=tenant, standard_name="Alice", term_type="Person"))
    await upsert_term(conn, Term(tenant_id=tenant, standard_name="Bob", term_type="Person"))
    # 没有为 KNOWS 声明任何组合约束 → 放开。
    await write_fact(conn, Fact(tenant_id=tenant, subject="Alice", predicate="KNOWS", object="Bob"))
