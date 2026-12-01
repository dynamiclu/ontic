"""SPARQL 查询：把 terms + facts 投影成 RDF，用 rdflib 跑标准 SPARQL。

- 实体 → ontokb:Term 资源（urn:ontic:<node_key>），带 standardName / termType 属性。
- 关系事实（object 是 node_key）→ 三元组 (subject, predicate, object)。
- 属性事实（object 是字面量）→ (subject, predicate, Literal)。
支持 SELECT 与 ASK；结果转成 JSON 友好结构。
"""

from __future__ import annotations

from urllib.parse import quote

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import RDF

from ontic.domain.entities import Fact, Term

ONTIC = Namespace("urn:ontic:")


def _slug(text: str) -> str:
    return quote(text, safe="")


def _term_uri(node_key: str) -> URIRef:
    return URIRef(ONTIC + _slug(node_key))


def build_facts_graph(terms: list[Term], facts: list[Fact]) -> Graph:
    g = Graph()
    g.bind("ontokb", ONTIC)
    node_keys = {t.node_key for t in terms}

    for t in terms:
        uri = _term_uri(t.node_key)
        g.add((uri, RDF.type, URIRef(ONTIC + "Term")))
        g.add((uri, URIRef(ONTIC + "standardName"), Literal(t.standard_name)))
        g.add((uri, URIRef(ONTIC + "termType"), Literal(t.term_type)))

    for f in facts:
        subject = _term_uri(f.subject)
        predicate = URIRef(ONTIC + _slug(f.predicate))
        if isinstance(f.object, str) and f.object in node_keys:
            g.add((subject, predicate, _term_uri(f.object)))
        elif f.object is not None:
            g.add((subject, predicate, Literal(f.object)))
    return g


def _to_python(term):
    if isinstance(term, Literal):
        return term.toPython()
    return str(term)


def run_sparql(terms: list[Term], facts: list[Fact], query: str) -> dict:
    g = build_facts_graph(terms, facts)
    result = g.query(query)

    if result.type == "ASK":
        return {"type": "ASK", "answer": bool(result.askAnswer)}

    variables = [str(v) for v in result.vars]
    bindings = [
        {v: _to_python(row[var]) for v, var in zip(variables, result.vars, strict=True)}
        for row in result
    ]
    return {"type": result.type, "vars": variables, "bindings": bindings}
