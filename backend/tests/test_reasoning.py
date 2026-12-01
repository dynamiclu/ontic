"""确定性推理：前向链（纯逻辑）+ 物化/真值维护/推导路径（服务层）。"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from ontic.domain import ontology as onto
from ontic.domain.entities import Fact, Term, upsert_term, write_fact
from ontic.domain.ontology import ValidationError
from ontic.reasoning import service as reasoning
from ontic.reasoning.engine import Rule, forward_chain


def _fact(id: str, s: str, p: str, o: str) -> Fact:
    return Fact(id=id, tenant_id="t", subject=s, predicate=p, object=o)


# ---- 纯前向链 ----

def test_forward_chain_transitivity():
    facts = [_fact("f1", "A", "IS_LOCATED_IN", "B"), _fact("f2", "B", "IS_LOCATED_IN", "C")]
    rules = [
        Rule(tenant_id="t", name="loc_trans", head="IS_LOCATED_IN",
             body=["IS_LOCATED_IN", "IS_LOCATED_IN"])
    ]
    produced = forward_chain(rules, facts)
    assert len(produced) == 1
    fact, deriv = produced[0]
    assert (fact.subject, fact.predicate, fact.object) == ("A", "IS_LOCATED_IN", "C")
    assert fact.derived is True
    assert deriv.rule_name == "loc_trans"
    assert deriv.premises == ["f1", "f2"]


def test_forward_chain_composition_renames_head():
    facts = [_fact("f1", "A", "HAS_PARENT", "B"), _fact("f2", "B", "HAS_PARENT", "C")]
    rules = [
        Rule(tenant_id="t", name="grandparent", head="HAS_GRANDPARENT",
             body=["HAS_PARENT", "HAS_PARENT"])
    ]
    fact, deriv = forward_chain(rules, facts)[0]
    assert (fact.subject, fact.predicate, fact.object) == ("A", "HAS_GRANDPARENT", "C")


def test_forward_chain_transitive_closure_reaches_fixpoint():
    facts = [
        _fact("f1", "A", "R", "B"),
        _fact("f2", "B", "R", "C"),
        _fact("f3", "C", "R", "D"),
    ]
    rules = [Rule(tenant_id="t", name="r_trans", head="R", body=["R", "R"])]
    got = {(f.subject, f.object) for f, _ in forward_chain(rules, facts)}
    assert got == {("A", "C"), ("B", "D"), ("A", "D")}


def test_forward_chain_skips_existing_fact():
    facts = [
        _fact("f1", "A", "R", "B"),
        _fact("f2", "B", "R", "C"),
        _fact("f3", "A", "R", "C"),  # 已存在，不重复产出
    ]
    rules = [Rule(tenant_id="t", name="r_trans", head="R", body=["R", "R"])]
    assert forward_chain(rules, facts) == []


def test_forward_chain_no_rules_is_noop():
    assert forward_chain([], [_fact("f1", "A", "R", "B")]) == []


def _fact_t(id, s, p, o, vf=None, vt=None):
    return Fact(id=id, tenant_id="t", subject=s, predicate=p, object=o, valid_from=vf, valid_to=vt)


def test_forward_chain_intersects_valid_interval():
    t1 = datetime(2020, 1, 1, tzinfo=UTC)
    t2 = datetime(2020, 3, 1, tzinfo=UTC)
    t3 = datetime(2020, 6, 1, tzinfo=UTC)
    t4 = datetime(2020, 12, 1, tzinfo=UTC)
    facts = [
        _fact_t("f1", "A", "R", "B", t1, t3),  # [Jan, Jun]
        _fact_t("f2", "B", "R", "C", t2, t4),  # [Mar, Dec] -> 交集 [Mar, Jun]
    ]
    rules = [Rule(tenant_id="t", name="r_trans", head="R", body=["R", "R"])]
    fact, _ = forward_chain(rules, facts)[0]
    assert fact.valid_from == t2
    assert fact.valid_to == t3


def test_forward_chain_skips_empty_intersection():
    t1 = datetime(2020, 1, 1, tzinfo=UTC)
    t2 = datetime(2020, 3, 1, tzinfo=UTC)
    t3 = datetime(2020, 6, 1, tzinfo=UTC)
    t4 = datetime(2020, 12, 1, tzinfo=UTC)
    facts = [
        _fact_t("f1", "A", "R", "B", t1, t2),  # [Jan, Mar]
        _fact_t("f2", "B", "R", "C", t3, t4),  # [Jun, Dec] -> 交集为空
    ]
    rules = [Rule(tenant_id="t", name="r_trans", head="R", body=["R", "R"])]
    assert forward_chain(rules, facts) == []


def test_forward_chain_treats_none_as_open_interval():
    t2 = datetime(2020, 3, 1, tzinfo=UTC)
    t3 = datetime(2020, 6, 1, tzinfo=UTC)
    facts = [
        _fact_t("f1", "A", "R", "B", None, t3),  # (-∞, Jun]
        _fact_t("f2", "B", "R", "C", t2, None),  # [Mar, +∞) -> 交集 [Mar, Jun]
    ]
    rules = [Rule(tenant_id="t", name="r_trans", head="R", body=["R", "R"])]
    fact, _ = forward_chain(rules, facts)[0]
    assert fact.valid_from == t2
    assert fact.valid_to == t3


# ---- 服务层：物化 + 真值维护 + 推导路径 ----

async def _seed_location_chain(conn, tenant: str):
    """确认 Place 类型 + IS_LOCATED_IN 关系，造 Beijing->China->Asia 两条关系事实。"""
    await onto.create_relation_type(
        conn, onto.RelationType(tenant_id=tenant, relation_type="IS_LOCATED_IN")
    )
    await conn.execute(
        "UPDATE tenant_relation_types SET status='confirmed' WHERE tenant_id=?", (tenant,)
    )
    await onto.create_term_type(conn, onto.TermType(tenant_id=tenant, value="Place"))
    await conn.execute(
        "UPDATE ontology_term_types SET status='confirmed' WHERE tenant_id=? AND value='Place'",
        (tenant,),
    )
    await conn.commit()

    for name in ["Beijing", "China", "Asia"]:
        await upsert_term(conn, Term(tenant_id=tenant, standard_name=name, term_type="Place"))
    await write_fact(conn, Fact(tenant_id=tenant, subject="Beijing", predicate="IS_LOCATED_IN",
                                object="China"))
    await write_fact(conn, Fact(tenant_id=tenant, subject="China", predicate="IS_LOCATED_IN",
                                object="Asia"))


@pytest.mark.asyncio
async def test_run_reasoning_materializes_and_explains(conn):
    tenant = "t1"
    await _seed_location_chain(conn, tenant)
    await reasoning.create_rule(
        conn, Rule(tenant_id=tenant, name="loc_trans", head="IS_LOCATED_IN",
                   body=["IS_LOCATED_IN", "IS_LOCATED_IN"])
    )

    result = await reasoning.run_reasoning(conn, tenant)
    assert result["derived_count"] == 1
    d = result["derivations"][0]
    assert (d["subject"], d["predicate"], d["object"]) == ("Beijing", "IS_LOCATED_IN", "Asia")
    assert d["rule_name"] == "loc_trans"
    assert len(d["premises"]) == 2

    derivs = await reasoning.list_derivations(conn, tenant)
    assert len(derivs) == 1
    assert derivs[0]["predicate"] == "IS_LOCATED_IN"


@pytest.mark.asyncio
async def test_run_reasoning_truth_maintenance(conn):
    tenant = "t2"
    await _seed_location_chain(conn, tenant)
    await reasoning.create_rule(
        conn, Rule(tenant_id=tenant, name="loc_trans", head="IS_LOCATED_IN",
                   body=["IS_LOCATED_IN", "IS_LOCATED_IN"])
    )
    await reasoning.run_reasoning(conn, tenant)

    # 删除 China->Asia，重跑后依赖它的 Beijing->Asia 推断应消失。
    await conn.execute(
        "DELETE FROM facts WHERE tenant_id=? AND subject='China' AND predicate='IS_LOCATED_IN'",
        (tenant,),
    )
    await conn.commit()

    result = await reasoning.run_reasoning(conn, tenant)
    assert result["derived_count"] == 0
    assert await reasoning.list_derivations(conn, tenant) == []


@pytest.mark.asyncio
async def test_run_reasoning_persists_valid_interval(conn):
    tenant = "t6"
    await onto.create_relation_type(
        conn, onto.RelationType(tenant_id=tenant, relation_type="IS_LOCATED_IN")
    )
    await conn.execute(
        "UPDATE tenant_relation_types SET status='confirmed' WHERE tenant_id=?", (tenant,)
    )
    await onto.create_term_type(conn, onto.TermType(tenant_id=tenant, value="Place"))
    await conn.execute(
        "UPDATE ontology_term_types SET status='confirmed' WHERE tenant_id=? AND value='Place'",
        (tenant,),
    )
    await conn.commit()
    for name in ["A", "B", "C"]:
        await upsert_term(conn, Term(tenant_id=tenant, standard_name=name, term_type="Place"))

    t1 = datetime(2020, 1, 1, tzinfo=UTC)
    t2 = datetime(2020, 3, 1, tzinfo=UTC)
    t3 = datetime(2020, 6, 1, tzinfo=UTC)
    t4 = datetime(2020, 12, 1, tzinfo=UTC)
    await write_fact(
        conn, Fact(tenant_id=tenant, subject="A", predicate="IS_LOCATED_IN", object="B",
                   valid_from=t1, valid_to=t3)
    )
    await write_fact(
        conn, Fact(tenant_id=tenant, subject="B", predicate="IS_LOCATED_IN", object="C",
                   valid_from=t2, valid_to=t4)
    )
    await reasoning.create_rule(
        conn, Rule(tenant_id=tenant, name="loc_trans", head="IS_LOCATED_IN",
                   body=["IS_LOCATED_IN", "IS_LOCATED_IN"])
    )
    await reasoning.run_reasoning(conn, tenant)

    derivs = await reasoning.list_derivations(conn, tenant)
    assert len(derivs) == 1
    assert derivs[0]["valid_from"] == t2.isoformat()
    assert derivs[0]["valid_to"] == t3.isoformat()


@pytest.mark.asyncio
async def test_create_rule_rejects_unconfirmed_predicate(conn):
    tenant = "t3"
    with pytest.raises(ValidationError):
        await reasoning.create_rule(
            conn, Rule(tenant_id=tenant, name="bad", head="NOPE", body=["ALSO_NOPE"])
        )


@pytest.mark.asyncio
async def test_create_rule_rejects_empty_body(conn):
    tenant = "t4"
    await onto.create_relation_type(conn, onto.RelationType(tenant_id=tenant, relation_type="R"))
    await conn.execute(
        "UPDATE tenant_relation_types SET status='confirmed' WHERE tenant_id=?", (tenant,)
    )
    await conn.commit()
    with pytest.raises(ValidationError):
        await reasoning.create_rule(conn, Rule(tenant_id=tenant, name="empty", head="R", body=[]))


@pytest.mark.asyncio
async def test_reasoning_api_round_trip(client):
    await client.post("/api/ontology/relation-types", json={"relation_type": "IS_LOCATED_IN"})
    await client.post("/api/ontology/term-types", json={"value": "Place"})
    await client.post("/api/ontology/confirm")
    for name in ["Beijing", "China", "Asia"]:
        await client.post("/api/terms", json={"standard_name": name, "term_type": "Place"})
    await client.post(
        "/api/facts", json={"subject": "Beijing", "predicate": "IS_LOCATED_IN", "object": "China"}
    )
    await client.post(
        "/api/facts", json={"subject": "China", "predicate": "IS_LOCATED_IN", "object": "Asia"}
    )

    r = await client.post(
        "/api/reasoning/rules",
        json={"name": "loc_trans", "head": "IS_LOCATED_IN",
              "body": ["IS_LOCATED_IN", "IS_LOCATED_IN"]},
    )
    assert r.status_code == 201

    r = await client.post("/api/reasoning/run")
    assert r.status_code == 200
    assert r.json()["derived_count"] == 1

    derivs = (await client.get("/api/reasoning/derivations")).json()["derivations"]
    assert len(derivs) == 1
    assert derivs[0]["subject"] == "Beijing" and derivs[0]["object"] == "Asia"
    assert derivs[0]["rule_name"] == "loc_trans"
