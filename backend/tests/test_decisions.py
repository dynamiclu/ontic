"""决策智能：一等决策对象 + 因果链 + 合规门禁 + PROV-O 导出。"""

from __future__ import annotations

import pytest

from ontic.domain import decisions as dsvc
from ontic.domain.decisions import Decision, DecisionLink, DecisionLinkType
from ontic.domain.ontology import ValidationError
from ontic.provenance import export as prov_export


async def _record(conn, tenant: str, *, did: str | None = None, category="c", outcome="o",
                  confidence=None, decision_maker=None) -> str:
    d = Decision(tenant_id=tenant, category=category, outcome=outcome,
                 confidence=confidence, decision_maker=decision_maker)
    if did:
        d.id = did
    await dsvc.record_decision(conn, d)
    return d.id


# ---- 决策对象 ----

@pytest.mark.asyncio
async def test_record_and_get_decision(conn):
    tenant = "t1"
    await _record(conn, tenant, did="d1", category="vendor", outcome="selected_aws",
                  confidence=0.9, decision_maker="alice")
    d = await dsvc.get_decision(conn, tenant, "d1")
    assert d.category == "vendor"
    assert d.outcome == "selected_aws"
    assert d.confidence == 0.9
    assert d.decision_maker == "alice"


@pytest.mark.asyncio
async def test_record_rejects_bad_confidence(conn):
    with pytest.raises(ValidationError):
        await _record(conn, "t1", confidence=1.5)


@pytest.mark.asyncio
async def test_record_rejects_empty_category(conn):
    with pytest.raises(ValidationError):
        await _record(conn, "t1", category="   ", outcome="o")


# ---- 因果链 ----

@pytest.mark.asyncio
async def test_trace_chain_and_impact(conn):
    tenant = "t1"
    await _record(conn, tenant, did="a", outcome="applied")
    await _record(conn, tenant, did="b", outcome="approved")
    await _record(conn, tenant, did="c", outcome="rate_set")
    await dsvc.add_causal_relationship(conn, DecisionLink(
        tenant_id=tenant, source_decision="a", target_decision="b",
        relationship_type=DecisionLinkType.caused))
    await dsvc.add_causal_relationship(conn, DecisionLink(
        tenant_id=tenant, source_decision="b", target_decision="c",
        relationship_type=DecisionLinkType.influenced))

    chain = await dsvc.trace_decision_chain(conn, tenant, "c")
    assert {n["id"] for n in chain["nodes"]} == {"a", "b", "c"}
    assert len(chain["links"]) == 2

    impact = await dsvc.analyze_decision_impact(conn, tenant, "a")
    assert {n["id"] for n in impact["nodes"]} == {"a", "b", "c"}


@pytest.mark.asyncio
async def test_add_link_rejects_missing_target(conn):
    tenant = "t1"
    await _record(conn, tenant, did="a")
    with pytest.raises(ValidationError):
        await dsvc.add_causal_relationship(conn, DecisionLink(
            tenant_id=tenant, source_decision="a", target_decision="ghost",
            relationship_type=DecisionLinkType.caused))


@pytest.mark.asyncio
async def test_add_link_rejects_self(conn):
    tenant = "t1"
    await _record(conn, tenant, did="a")
    with pytest.raises(ValidationError):
        await dsvc.add_causal_relationship(conn, DecisionLink(
            tenant_id=tenant, source_decision="a", target_decision="a",
            relationship_type=DecisionLinkType.caused))


@pytest.mark.asyncio
async def test_trace_chain_rejects_unknown_decision(conn):
    with pytest.raises(ValidationError):
        await dsvc.trace_decision_chain(conn, "t1", "nope")


# ---- 合规门禁 ----

def test_check_decision_rules():
    ok = dsvc.check_decision_rules(outcome="approved", confidence=0.9, decision_maker="alice")
    assert ok["compliant"] is True
    assert ok["violations"] == []

    bad = dsvc.check_decision_rules(outcome="approved", confidence=0.5, decision_maker="")
    assert bad["compliant"] is False
    assert len(bad["violations"]) == 2


def test_check_decision_rules_allowed_outcomes():
    r = dsvc.check_decision_rules(
        outcome="approved", confidence=0.9, decision_maker="alice",
        allowed_outcomes={"approved", "rejected"},
    )
    assert r["compliant"] is True

    r = dsvc.check_decision_rules(
        outcome="pending", confidence=0.9, decision_maker="alice",
        allowed_outcomes={"approved", "rejected"},
    )
    assert r["compliant"] is False


# ---- PROV-O 导出 ----

def test_export_decisions_prov():
    d = Decision(id="d1", tenant_id="t1", category="vendor", outcome="selected_aws",
                 confidence=0.9, decision_maker="alice", provenance_id="p1")
    link = DecisionLink(id="l1", tenant_id="t1", source_decision="d1",
                        target_decision="d2", relationship_type=DecisionLinkType.caused)
    ttl = prov_export.export_decisions([d], [link])
    assert "prov:Entity" in ttl
    assert "wasInfluencedBy" in ttl
    assert "selected_aws" in ttl
    assert "CAUSED" in ttl


# ---- API 闭环 ----

@pytest.mark.asyncio
async def test_decisions_api_round_trip(client):
    a = (await client.post(
        "/api/decisions", json={"category": "vendor", "outcome": "applied"}
    )).json()
    b = (await client.post(
        "/api/decisions", json={"category": "vendor", "outcome": "approved"}
    )).json()
    assert a["decision_id"] and a["provenance_id"]

    r = await client.post("/api/decisions/links", json={
        "source_decision": a["decision_id"], "target_decision": b["decision_id"],
        "relationship_type": "CAUSED",
    })
    assert r.status_code == 201

    chain = (await client.get(f"/api/decisions/{b['decision_id']}/chain")).json()
    assert {n["id"] for n in chain["nodes"]} == {a["decision_id"], b["decision_id"]}

    impact = (await client.get(f"/api/decisions/{a['decision_id']}/impact")).json()
    assert len(impact["nodes"]) == 2

    prov = (await client.get("/api/decisions/export/prov")).text
    assert "prov:Entity" in prov and "wasInfluencedBy" in prov

    check = (await client.post("/api/decisions/check-rules", json={
        "outcome": "approved", "confidence": 0.9, "decision_maker": "alice",
    })).json()
    assert check["compliant"] is True
