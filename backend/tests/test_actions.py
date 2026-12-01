"""动作（Action）：定义、草稿/确认、校验、执行、运行历史。"""

from __future__ import annotations

import pytest

from ontic.domain import actions as actions_svc
from ontic.domain import ontology as onto
from ontic.domain.actions import (
    ActionParameter,
    ActionType,
    ActionValidation,
)
from ontic.domain.entities import Term, list_facts, upsert_term
from ontic.domain.ontology import ValidationError


async def _confirm_term_type(conn, tenant, value, extra_fields=None):
    await onto.create_term_type(
        conn, onto.TermType(tenant_id=tenant, value=value, extra_fields=extra_fields or {})
    )
    await conn.execute(
        "UPDATE ontology_term_types SET status='confirmed' WHERE tenant_id=? AND value=?",
        (tenant, value),
    )
    await conn.commit()


async def _confirm_relation(conn, tenant, relation):
    await onto.create_relation_type(
        conn, onto.RelationType(tenant_id=tenant, relation_type=relation)
    )
    await conn.execute(
        "UPDATE tenant_relation_types SET status='confirmed' WHERE tenant_id=? AND relation_type=?",
        (tenant, relation),
    )
    await conn.commit()


async def _confirm_action(conn, tenant, action: ActionType) -> ActionType:
    await actions_svc.create_action_type(conn, action)
    await conn.execute(
        "UPDATE action_types SET status='confirmed' WHERE tenant_id=? AND name=?",
        (tenant, action.name),
    )
    await conn.commit()
    return action


@pytest.mark.asyncio
async def test_create_and_list_action(conn):
    tenant = "t1"
    await actions_svc.create_action_type(
        conn, ActionType(tenant_id=tenant, name="ECHO",
                         parameters=[ActionParameter(name="message", value_type="string")])
    )
    drafts = await actions_svc.list_action_types(conn, tenant, status="draft")
    assert [a.name for a in drafts] == ["ECHO"]
    assert drafts[0].parameters[0].value_type == "string"


@pytest.mark.asyncio
async def test_create_rejects_bad_name(conn):
    with pytest.raises(ValidationError):
        await actions_svc.create_action_type(conn, ActionType(tenant_id="t", name="lowercase"))


@pytest.mark.asyncio
async def test_create_rejects_bad_implementation(conn):
    with pytest.raises(ValidationError):
        await actions_svc.create_action_type(
            conn, ActionType(tenant_id="t", name="X", implementation="unknown")
        )


@pytest.mark.asyncio
async def test_execute_set_property(conn):
    tenant = "t2"
    await _confirm_term_type(conn, tenant, "Person", extra_fields={"HAS_AGE": "integer"})
    await upsert_term(conn, Term(tenant_id=tenant, standard_name="Alice", term_type="Person"))
    await _confirm_action(
        conn, tenant,
        ActionType(
            tenant_id=tenant, name="SET_PROPERTY",
            parameters=[
                ActionParameter(name="subject", value_type="entity_ref"),
                ActionParameter(name="predicate", value_type="string"),
                ActionParameter(name="object", value_type="integer"),
            ],
        ),
    )

    result = await actions_svc.execute_action(
        conn, tenant, "SET_PROPERTY",
        {"subject": "Alice", "predicate": "HAS_AGE", "object": 30},
    )
    assert result["status"] == "success"
    facts = await list_facts(conn, tenant, subject="Alice")
    assert [f.object for f in facts] == [30]


@pytest.mark.asyncio
async def test_execute_link_entities(conn):
    tenant = "t3"
    await _confirm_term_type(conn, tenant, "Person")
    await _confirm_relation(conn, tenant, "KNOWS")
    await upsert_term(conn, Term(tenant_id=tenant, standard_name="Alice", term_type="Person"))
    await upsert_term(conn, Term(tenant_id=tenant, standard_name="Bob", term_type="Person"))
    await _confirm_action(
        conn, tenant,
        ActionType(
            tenant_id=tenant, name="LINK_ENTITIES",
            parameters=[
                ActionParameter(name="subject", value_type="entity_ref"),
                ActionParameter(name="relation", value_type="string"),
                ActionParameter(name="object", value_type="entity_ref"),
            ],
        ),
    )

    result = await actions_svc.execute_action(
        conn, tenant, "LINK_ENTITIES",
        {"subject": "Alice", "relation": "KNOWS", "object": "Bob"},
    )
    assert result["status"] == "success"
    facts = await list_facts(conn, tenant, subject="Alice")
    assert [f.object for f in facts] == ["Bob"]


@pytest.mark.asyncio
async def test_execute_validation_failed(conn):
    tenant = "t4"
    await _confirm_term_type(conn, tenant, "Person", extra_fields={"status": "string"})
    await upsert_term(
        conn, Term(tenant_id=tenant, standard_name="Alice", term_type="Person",
                   extra_properties={"status": "approved"})
    )
    await _confirm_action(
        conn, tenant,
        ActionType(
            tenant_id=tenant, name="SET_PROPERTY",
            parameters=[
                ActionParameter(name="subject", value_type="entity_ref"),
                ActionParameter(name="predicate", value_type="string"),
                ActionParameter(name="object", value_type="string"),
            ],
            validations=[
                ActionValidation(type="entity_property", subject_param="subject",
                                 property="status", operator="==", value="pending")
            ],
        ),
    )

    result = await actions_svc.execute_action(
        conn, tenant, "SET_PROPERTY",
        {"subject": "Alice", "predicate": "note", "object": "x"},
    )
    assert result["status"] == "validation_failed"
    assert len(result["violations"]) == 1


@pytest.mark.asyncio
async def test_execute_unconfirmed_action_rejected(conn):
    tenant = "t5"
    await actions_svc.create_action_type(
        conn, ActionType(tenant_id=tenant, name="ECHO",
                         parameters=[ActionParameter(name="message", value_type="string")])
    )
    with pytest.raises(ValidationError):
        await actions_svc.execute_action(conn, tenant, "ECHO", {"message": "hi"})


@pytest.mark.asyncio
async def test_action_runs_recorded(conn):
    tenant = "t6"
    await _confirm_action(
        conn, tenant,
        ActionType(tenant_id=tenant, name="ECHO",
                   parameters=[ActionParameter(name="message", value_type="string")])
    )
    await actions_svc.execute_action(conn, tenant, "ECHO", {"message": "hello"})

    runs = await actions_svc.list_action_runs(conn, tenant, action_name="ECHO")
    assert len(runs) == 1
    assert runs[0]["status"] == "success"
    assert runs[0]["output"] == {"echo": "hello"}


@pytest.mark.asyncio
async def test_execute_set_order_status(conn):
    tenant = "t8"
    await _confirm_term_type(
        conn, tenant, "Order",
        extra_fields={"status": "string", "total_amount": "number", "placed_at": "string"},
    )
    await upsert_term(conn, Term(tenant_id=tenant, node_key="o1", standard_name="o1",
                                 term_type="Order", extra_properties={"status": "待付款"}))
    await _confirm_action(
        conn, tenant,
        ActionType(
            tenant_id=tenant, name="SET_ORDER_STATUS",
            parameters=[
                ActionParameter(name="order_id", value_type="entity_ref"),
                ActionParameter(name="status", value_type="string"),
            ],
            validations=[
                ActionValidation(type="entity_property", subject_param="order_id",
                                 property="status", operator="!=", value="已完成"),
            ],
        ),
    )

    result = await actions_svc.execute_action(
        conn, tenant, "SET_ORDER_STATUS", {"order_id": "o1", "status": "已付款"}
    )
    assert result["status"] == "success"


@pytest.mark.asyncio
async def test_execute_add_stock(conn):
    tenant = "t9"
    await _confirm_term_type(
        conn, tenant, "Book",
        extra_fields={"stock": "integer", "title": "string", "isbn": "string",
                      "price": "number", "promo_price": "number"},
    )
    await upsert_term(conn, Term(tenant_id=tenant, node_key="b1", standard_name="b1",
                                 term_type="Book", extra_properties={"stock": 50}))
    await _confirm_action(
        conn, tenant,
        ActionType(
            tenant_id=tenant, name="ADD_STOCK",
            parameters=[
                ActionParameter(name="book_id", value_type="entity_ref"),
                ActionParameter(name="quantity", value_type="integer"),
            ],
        ),
    )

    result = await actions_svc.execute_action(
        conn, tenant, "ADD_STOCK", {"book_id": "b1", "quantity": 20}
    )
    assert result["status"] == "success"
    assert result["output"]["stock"] == 70


@pytest.mark.asyncio
async def test_execute_rate_book(conn):
    tenant = "t10"
    await _confirm_term_type(conn, tenant, "User")
    await _confirm_term_type(
        conn, tenant, "Book",
        extra_fields={"stock": "integer", "title": "string", "isbn": "string",
                      "price": "number", "promo_price": "number"},
    )
    await _confirm_relation(conn, tenant, "REVIEWED")
    await upsert_term(conn, Term(tenant_id=tenant, node_key="u1", standard_name="u1",
                                 term_type="User"))
    await upsert_term(conn, Term(tenant_id=tenant, node_key="b1", standard_name="b1",
                                 term_type="Book"))
    await _confirm_action(
        conn, tenant,
        ActionType(
            tenant_id=tenant, name="RATE_BOOK",
            parameters=[
                ActionParameter(name="user_id", value_type="entity_ref"),
                ActionParameter(name="book_id", value_type="entity_ref"),
            ],
        ),
    )

    result = await actions_svc.execute_action(
        conn, tenant, "RATE_BOOK", {"user_id": "u1", "book_id": "b1"}
    )
    assert result["status"] == "success"
    facts = await list_facts(conn, tenant, subject="u1")
    assert [f.object for f in facts] == ["b1"]


@pytest.mark.asyncio
async def test_confirm_action_keeps_confirmed_term_types(conn):
    from ontic.domain import ontology_lifecycle as lifecycle

    tenant = "t7"
    await _confirm_term_type(conn, tenant, "Person")
    await actions_svc.create_action_type(
        conn, ActionType(tenant_id=tenant, name="ECHO",
                         parameters=[ActionParameter(name="message", value_type="string")])
    )

    promoted = await lifecycle.confirm_ontology(conn, tenant)
    assert promoted["actions"] == 1
    confirmed = await onto.list_term_types(conn, tenant, status="confirmed")
    assert [t.value for t in confirmed] == ["Person"]


@pytest.mark.asyncio
async def test_actions_api_round_trip(client):
    await client.post("/api/ontology/term-types", json={"value": "Person"})
    await client.post("/api/ontology/confirm")
    await client.post("/api/terms", json={"standard_name": "Alice", "term_type": "Person"})

    r = await client.post(
        "/api/ontology/action-types",
        json={"name": "ECHO", "parameters": [{"name": "message", "value_type": "string"}]},
    )
    assert r.status_code == 201

    # 确认（动作随本体 confirm 一起提升）
    await client.post("/api/ontology/confirm")

    r = await client.post(
        "/api/ontology/action-types/ECHO/execute", json={"input": {"message": "hi"}}
    )
    assert r.status_code == 200
    assert r.json()["status"] == "success"

    runs = (await client.get("/api/action-runs")).json()["runs"]
    assert len(runs) == 1
