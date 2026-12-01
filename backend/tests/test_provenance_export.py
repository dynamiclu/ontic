"""溯源落库与 RDF/PROV-O 导出。"""

from __future__ import annotations

import pytest

from ontic.domain.ontology import RelationType, TermType, VocabularyEntry
from ontic.provenance import export as prov_export
from ontic.provenance import store as prov_store
from ontic.provenance.model import ProvenanceKind, ProvenanceRecord


@pytest.mark.asyncio
async def test_provenance_round_trip(conn):
    rec = ProvenanceRecord(
        id="p1", tenant_id="t1", kind=ProvenanceKind.manual,
        attributed_to="alice", generated_by="api:upsert_term",
        derived_from=["p0"], informed_by=["p0"],
    )
    await prov_store.insert_provenance(conn, rec)

    got = await prov_store.get_provenance(conn, "p1")
    assert got.attributed_to == "alice"
    assert got.derived_from == ["p0"]
    assert got.informed_by == ["p0"]


def test_export_prov_contains_prov_entity():
    rec = ProvenanceRecord(
        id="p1", tenant_id="t1", kind=ProvenanceKind.reasoning,
        attributed_to="engine", generated_by="reasoning:forward-chain",
        derived_from=["p0"],
    )
    ttl = prov_export.export_prov([rec])
    assert "@prefix prov:" in ttl
    assert "prov:Entity" in ttl
    assert "wasAttributedTo" in ttl
    assert "wasGeneratedBy" in ttl


def test_export_ontology_owl():
    term_types = [TermType(tenant_id="t1", value="Person", status="confirmed")]
    relations = [RelationType(tenant_id="t1", relation_type="KNOWS", status="confirmed")]
    ttl = prov_export.export_ontology(term_types, relations)
    assert "owl:Class" in ttl
    assert "owl:ObjectProperty" in ttl
    assert "Person" in ttl
    assert "KNOWS" in ttl


def test_export_skos_vocabulary():
    vocab = [
        VocabularyEntry(
            tenant_id="t1", concept="组织", alt_labels=["机构"], broader=None,
            definition="企业或部门",
        )
    ]
    ttl = prov_export.export_skos(vocab)
    assert "skos:Concept" in ttl
    assert "skos:altLabel" in ttl
    assert "机构" in ttl
