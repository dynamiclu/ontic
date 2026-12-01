"""推理广度：Datalog（递归）/ Rete（生产规则）/ SPARQL（rdflib 查询）。"""

from __future__ import annotations

import pytest

from ontic.domain.entities import Fact, Term
from ontic.domain.ontology import ValidationError
from ontic.reasoning.datalog import evaluate, parse_program
from ontic.reasoning.rete import Condition, match_rules
from ontic.reasoning.rete import Rule as ReteRule
from ontic.reasoning.sparql import run_sparql


def _fact(id: str, s: str, p: str, o: str) -> Fact:
    return Fact(id=id, tenant_id="t", subject=s, predicate=p, object=o)


# ---- Datalog ----

def test_datalog_transitive_closure():
    facts = [
        _fact("f1", "a", "IS_PARENT_OF", "b"),
        _fact("f2", "b", "IS_PARENT_OF", "c"),
        _fact("f3", "c", "IS_PARENT_OF", "d"),
    ]
    rules = parse_program(
        "IS_DESCENDANT_OF(?X, ?Y) :- IS_PARENT_OF(?X, ?Y)\n"
        "IS_DESCENDANT_OF(?X, ?Z) :- IS_PARENT_OF(?X, ?Y), IS_DESCENDANT_OF(?Y, ?Z)\n"
    )
    results = evaluate(rules, facts, "t")
    got = {(r.fact.subject, r.fact.object) for r in results}
    assert got == {("a", "b"), ("a", "c"), ("a", "d"), ("b", "c"), ("b", "d"), ("c", "d")}
    assert all(r.fact.predicate == "IS_DESCENDANT_OF" for r in results)


def test_datalog_composition_with_premises():
    facts = [
        _fact("f1", "a", "WORKS_FOR", "b"),
        _fact("f2", "b", "LOCATED_IN", "c"),
    ]
    rules = parse_program("WORKS_IN(?X, ?Z) :- WORKS_FOR(?X, ?Y), LOCATED_IN(?Y, ?Z)")
    results = evaluate(rules, facts, "t")
    assert len(results) == 1
    assert (results[0].fact.subject, results[0].fact.predicate, results[0].fact.object) == (
        "a", "WORKS_IN", "c",
    )
    assert results[0].premises == ["f1", "f2"]


def test_datalog_non_linear_join():
    facts = [
        _fact("f1", "a", "P", "b"),
        _fact("f2", "b", "Q", "c"),
        _fact("f3", "a", "S", "c"),
    ]
    rules = parse_program("R(?X, ?Z) :- P(?X, ?Y), Q(?Y, ?Z), S(?X, ?Z)")
    results = evaluate(rules, facts, "t")
    assert len(results) == 1
    assert (results[0].fact.subject, results[0].fact.object) == ("a", "c")


def test_datalog_parse_error():
    with pytest.raises(ValidationError):
        parse_program("this is not a rule")


# ---- Rete ----

def test_rete_matches_conditions():
    terms = [
        Term(tenant_id="t", node_key="tx1", standard_name="Alice", term_type="Person",
             extra_properties={"amount": 15000, "country": "IR"}),
        Term(tenant_id="t", node_key="tx2", standard_name="Bob", term_type="Person",
             extra_properties={"amount": 5000, "country": "DE"}),
    ]
    rules = [
        ReteRule(
            name="aml_flag",
            conditions=[
                Condition(field="amount", operator=">", value=10000),
                Condition(field="country", operator="in", value=["IR", "KP", "SY"]),
            ],
            conclusion="flag_for_compliance_review",
        )
    ]
    matches = match_rules(rules, terms)
    assert len(matches) == 1
    assert matches[0]["node_key"] == "tx1"
    assert matches[0]["conclusion"] == "flag_for_compliance_review"


# ---- SPARQL ----

def test_sparql_select_property():
    terms = [Term(tenant_id="t", node_key="a", standard_name="Alice", term_type="Person")]
    facts = [Fact(id="f1", tenant_id="t", subject="a", predicate="HAS_AGE", object=30)]
    result = run_sparql(
        terms,
        facts,
        "PREFIX ontokb: <urn:ontic:> SELECT ?o WHERE { ontokb:a ontokb:HAS_AGE ?o }",
    )
    assert result["type"] == "SELECT"
    assert result["bindings"] == [{"o": 30}]


def test_sparql_ask():
    terms = [Term(tenant_id="t", node_key="a", standard_name="Alice", term_type="Person")]
    facts = [Fact(id="f1", tenant_id="t", subject="a", predicate="HAS_AGE", object=30)]
    result = run_sparql(
        terms,
        facts,
        "PREFIX ontokb: <urn:ontic:> ASK { ontokb:a ontokb:HAS_AGE 30 }",
    )
    assert result["type"] == "ASK"
    assert result["answer"] is True
