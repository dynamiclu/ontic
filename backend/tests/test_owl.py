"""本体 OWL 互操作：导出 / 导入 / 应用。"""

from __future__ import annotations

import pytest

TTL = """@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

<urn:ontic:ontology:Person> a owl:Class ; rdfs:label "Person" .
<urn:ontic:ontology:KNOWS> a owl:ObjectProperty ;
    rdfs:domain <urn:ontic:ontology:Person> ;
    rdfs:range <urn:ontic:ontology:Person> .
"""


async def _setup(client):
    await client.post(
        "/api/ontology/term-types", json={"value": "Person", "extra_fields": {"AGE": "integer"}}
    )
    await client.post("/api/ontology/relation-types", json={"relation_type": "KNOWS"})
    await client.post(
        "/api/ontology/constraints",
        json={
            "subject_term_type": "Person",
            "relation_type": "KNOWS",
            "object_term_type": "Person",
        },
    )
    await client.post("/api/ontology/confirm")


@pytest.mark.asyncio
async def test_export_owl(client):
    await _setup(client)
    r = await client.post("/api/ontology/export/owl?format=turtle")
    assert r.status_code == 200
    text = r.text
    assert "owl:Class" in text
    assert "owl:ObjectProperty" in text
    assert "owl:DatatypeProperty" in text


@pytest.mark.asyncio
async def test_import_owl_roundtrip(client):
    # 上传一个 OWL 文档。
    upload = await client.post(
        "/api/documents",
        files={"file": ("model.ttl", TTL.encode("utf-8"), "text/turtle")},
    )
    assert upload.status_code == 201
    doc_id = upload.json()["document"]["id"]

    imported = await client.post("/api/ontology/import/owl", json={"document_id": doc_id})
    assert imported.status_code == 200, imported.text
    body = imported.json()
    assert "Person" in body["diff"]["new_term_types"]
    assert "KNOWS" in body["diff"]["new_relation_types"]

    # 应用导入 → confirm，Person 成为已确认实体类型。
    apply = await client.post(f"/api/ontology/imports/{body['import_id']}/apply")
    assert apply.status_code == 200
    assert apply.json()["promoted"]["term_types"] >= 1

    term_types = await client.get("/api/ontology/term-types?status_=confirmed")
    values = [t["value"] for t in term_types.json()["term_types"]]
    assert "Person" in values


@pytest.mark.asyncio
async def test_import_bad_rdf_rejected(client):
    upload = await client.post(
        "/api/documents",
        files={"file": ("bad.ttl", b"this is not turtle", "text/turtle")},
    )
    doc_id = upload.json()["document"]["id"]
    r = await client.post("/api/ontology/import/owl", json={"document_id": doc_id})
    assert r.status_code == 400
