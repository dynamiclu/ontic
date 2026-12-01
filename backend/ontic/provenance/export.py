"""RDF 导出（P1）：PROV-O 溯源 + SKOS 词汇表 + OWL 本体骨架。

rdflib 只在这里被引用，业务代码不直接碰 RDF——导出是互操作/审计层，不是操作存储。
"""

from __future__ import annotations

from urllib.parse import quote

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import OWL, PROV, RDF, RDFS, SKOS

from ontic.domain.decisions import Decision, DecisionLink
from ontic.domain.ontology import RelationType, TermType, VocabularyEntry
from ontic.provenance.model import ProvenanceRecord

ONTIC = Namespace("urn:ontic:")


def _uri(segment: str) -> URIRef:
    return URIRef(ONTIC + segment)


def _slug(text: str) -> str:
    return quote(text, safe="")


def export_prov(records: list[ProvenanceRecord]) -> str:
    """把溯源记录导出为 PROV-O Turtle。每条记录是一个 prov:Entity。"""
    g = Graph()
    for prefix, ns in (("prov", PROV), ("rdf", RDF), ("rdfs", RDFS), ("ontokb", ONTIC)):
        g.bind(prefix, ns)

    for rec in records:
        ent = _uri(f"provenance/{rec.id}")
        g.add((ent, RDF.type, PROV.Entity))
        g.add((ent, URIRef(ONTIC + "tenantId"), Literal(rec.tenant_id)))
        g.add((ent, URIRef(ONTIC + "kind"), Literal(rec.kind.value)))
        g.add((ent, URIRef(ONTIC + "recordedAt"), Literal(rec.recorded_at.isoformat())))

        if rec.attributed_to:
            agent = _uri(f"agent/{_slug(rec.attributed_to)}")
            g.add((agent, RDF.type, PROV.Agent))
            g.add((agent, RDFS.label, Literal(rec.attributed_to)))
            g.add((ent, PROV.wasAttributedTo, agent))
        if rec.generated_by:
            activity = _uri(f"activity/{_slug(rec.generated_by)}")
            g.add((activity, RDF.type, PROV.Activity))
            g.add((activity, RDFS.label, Literal(rec.generated_by)))
            g.add((ent, PROV.wasGeneratedBy, activity))
        for upstream in rec.derived_from:
            g.add((ent, PROV.wasDerivedFrom, _uri(f"provenance/{upstream}")))
        for informed in rec.informed_by:
            g.add((ent, PROV.wasInformedBy, _uri(f"provenance/{informed}")))

    return g.serialize(format="turtle")


def export_skos(vocabulary: list[VocabularyEntry]) -> str:
    """词汇表导出为 SKOS。"""
    g = Graph()
    g.bind("skos", SKOS)
    g.bind("rdf", RDF)

    for v in vocabulary:
        concept = _uri(f"concept/{_slug(v.concept)}")
        g.add((concept, RDF.type, SKOS.Concept))
        g.add((concept, SKOS.prefLabel, Literal(v.concept)))
        for label in v.alt_labels:
            g.add((concept, SKOS.altLabel, Literal(label)))
        if v.broader:
            g.add((concept, SKOS.broader, _uri(f"concept/{_slug(v.broader)}")))
        if v.definition:
            g.add((concept, SKOS.definition, Literal(v.definition)))

    return g.serialize(format="turtle")


def export_ontology(term_types: list[TermType], relation_types: list[RelationType]) -> str:
    """已确认本体骨架导出为 OWL：实体类型 → owl:Class，关系类型 → owl:ObjectProperty。

    只应传 confirmed 版本；调用方负责过滤（导出已确认版本才是对外契约）。
    """
    g = Graph()
    g.bind("owl", OWL)
    g.bind("rdf", RDF)
    g.bind("rdfs", RDFS)

    for tt in term_types:
        cls = _uri(f"class/{_slug(tt.value)}")
        g.add((cls, RDF.type, OWL.Class))
        g.add((cls, RDFS.label, Literal(tt.value)))
        if tt.description:
            g.add((cls, RDFS.comment, Literal(tt.description)))

    for rel in relation_types:
        prop = _uri(f"property/{_slug(rel.relation_type)}")
        g.add((prop, RDF.type, OWL.ObjectProperty))
        g.add((prop, RDFS.label, Literal(rel.example_phrase or rel.relation_type)))

    return g.serialize(format="turtle")


def export_decisions(decisions: list[Decision], links: list[DecisionLink]) -> str:
    """决策与因果链导出为 PROV-O。决策是一等 prov:Entity；因果链用 prov:wasInfluencedBy。

    方向约定：source → target 表示 source 导致/影响 target，故「果受因影响」
    （target prov:wasInfluencedBy source）。
    """
    g = Graph()
    for prefix, ns in (("prov", PROV), ("rdf", RDF), ("rdfs", RDFS), ("ontokb", ONTIC)):
        g.bind(prefix, ns)

    for d in decisions:
        ent = _uri(f"decision/{d.id}")
        g.add((ent, RDF.type, PROV.Entity))
        g.add((ent, RDFS.label, Literal(d.outcome)))
        g.add((ent, URIRef(ONTIC + "category"), Literal(d.category)))
        g.add((ent, URIRef(ONTIC + "outcome"), Literal(d.outcome)))
        if d.decision_maker:
            g.add((ent, URIRef(ONTIC + "decisionMaker"), Literal(d.decision_maker)))
        if d.confidence is not None:
            g.add((ent, URIRef(ONTIC + "confidence"), Literal(d.confidence)))
        if d.provenance_id:
            g.add((ent, PROV.wasAttributedTo, _uri(f"provenance/{d.provenance_id}")))

    for link in links:
        source = _uri(f"decision/{link.source_decision}")
        target = _uri(f"decision/{link.target_decision}")
        g.add((target, PROV.wasInfluencedBy, source))
        g.add((target, URIRef(ONTIC + "causalRelation"), Literal(link.relationship_type.value)))

    return g.serialize(format="turtle")
