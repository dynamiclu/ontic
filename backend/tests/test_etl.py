"""确定性 ETL：CSV 列映射 → 预览 → 导入实体与关系。"""

from __future__ import annotations

import pytest

CSV = "SKU,名称,价格,品类\nP001,苹果,5,水果\nP002,香蕉,3,水果\n"


async def _setup_ontology(client):
    await client.post(
        "/api/ontology/term-types", json={"value": "Product", "extra_fields": {"price": "integer"}}
    )
    await client.post("/api/ontology/term-types", json={"value": "Category"})
    await client.post("/api/ontology/relation-types", json={"relation_type": "BELONGS_TO"})
    await client.post(
        "/api/ontology/constraints",
        json={
            "subject_term_type": "Product",
            "relation_type": "BELONGS_TO",
            "object_term_type": "Category",
        },
    )
    r = await client.post("/api/ontology/confirm")
    assert r.status_code == 200


async def _upload_csv(client) -> str:
    r = await client.post(
        "/api/documents",
        files={"file": ("products.csv", CSV.encode("utf-8"), "text/csv")},
    )
    assert r.status_code == 201
    return r.json()["document"]["id"]


@pytest.mark.asyncio
async def test_etl_import(client):
    await _setup_ontology(client)
    doc_id = await _upload_csv(client)

    mapping = {
        "document_id": doc_id,
        "column_mappings": {
            "term_type": "Product",
            "standard_name_column": "名称",
            "property_columns": {"price": "价格"},
            "relation_mappings": [
                {
                    "relation_type": "BELONGS_TO",
                    "object_term_type": "Category",
                    "object_node_key_column": "品类",
                }
            ],
        },
        "node_key_template": "{SKU}",
    }
    saved = await client.post("/api/etl/mappings", json=mapping)
    assert saved.status_code == 201
    mapping_id = saved.json()["mapping"]["id"]

    preview = await client.post(f"/api/etl/mappings/{mapping_id}/preview")
    assert preview.status_code == 200
    assert preview.json()["total_rows"] == 2

    run = await client.post(f"/api/etl/mappings/{mapping_id}/run")
    assert run.status_code == 200, run.text
    stats = run.json()
    assert stats["rows"] == 2
    assert stats["entities_created"] >= 2  # 两个 Product
    assert stats["facts_created"] == 2  # 两个 BELONGS_TO 事实

    terms = await client.get("/api/terms")
    node_keys = {t["node_key"] for t in terms.json()["terms"]}
    assert {"P001", "P002", "水果"} <= node_keys

    facts = await client.get("/api/facts")
    predicates = [f["predicate"] for f in facts.json()["facts"]]
    assert predicates.count("BELONGS_TO") == 2


@pytest.mark.asyncio
async def test_etl_idempotent_by_node_key(client):
    await _setup_ontology(client)
    doc_id = await _upload_csv(client)
    mapping = {
        "document_id": doc_id,
        "column_mappings": {
            "term_type": "Product",
            "standard_name_column": "名称",
            "property_columns": {"price": "价格"},
            "relation_mappings": [],
        },
        "node_key_template": "{SKU}",
    }
    saved = await client.post("/api/etl/mappings", json=mapping)
    mapping_id = saved.json()["mapping"]["id"]

    await client.post(f"/api/etl/mappings/{mapping_id}/run")
    run2 = await client.post(f"/api/etl/mappings/{mapping_id}/run")
    assert run2.status_code == 200

    terms = await client.get("/api/terms")
    products = [t for t in terms.json()["terms"] if t["term_type"] == "Product"]
    assert len(products) == 2  # 幂等：不重复创建


@pytest.mark.asyncio
async def test_etl_rejects_unconfirmed_term_type(client):
    doc_id = await _upload_csv(client)
    mapping = {
        "document_id": doc_id,
        "column_mappings": {"term_type": "Product", "standard_name_column": "名称"},
        "node_key_template": "{SKU}",
    }
    saved = await client.post("/api/etl/mappings", json=mapping)
    mapping_id = saved.json()["mapping"]["id"]
    r = await client.post(f"/api/etl/mappings/{mapping_id}/run")
    assert r.status_code == 400  # 实体类型未确认，预检失败
