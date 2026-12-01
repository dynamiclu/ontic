"""API 集成：本体定义 → 确认 → 实体写入 → 溯源/导出，走完整闭环。"""

from __future__ import annotations

import pytest


async def _post(client, path: str, body: dict | None = None):
    return await client.post(path, json=body)


@pytest.mark.asyncio
async def test_full_p1_loop(client):
    # 1. 定义实体类型草稿 + 关系类型草稿。
    r = await _post(
        client, "/api/ontology/term-types",
        {"value": "Person", "extra_fields": {"HAS_AGE": "integer"}},
    )
    assert r.status_code == 201
    r = await _post(
        client, "/api/ontology/relation-types",
        {"relation_type": "KNOWS", "example_phrase": "认识"},
    )
    assert r.status_code == 201

    # 2. 未确认前写实体应被拒（业务数据只引用已确认 schema）。
    r = await _post(
        client, "/api/terms",
        {"standard_name": "Alice", "term_type": "Person"},
    )
    assert r.status_code == 400

    # 3. 确认本体。
    r = await _post(client, "/api/ontology/confirm")
    assert r.status_code == 200
    assert r.json()["promoted"]["term_types"] == 1

    # 4. 现在能写实体了。
    r = await _post(
        client, "/api/terms",
        {"standard_name": "Alice", "term_type": "Person"},
    )
    assert r.status_code == 201
    assert r.json()["node_key"] == "Alice"
    assert r.json()["provenance_id"]

    # 5. 写事实。
    r = await _post(
        client, "/api/facts",
        {"subject": "Alice", "predicate": "HAS_AGE", "object": 30},
    )
    assert r.status_code == 201

    # 6. 溯源与导出可读。
    prov = await client.get("/api/provenance")
    assert prov.status_code == 200
    assert len(prov.json()["provenance"]) == 2

    ttl = await client.get("/api/provenance/export/prov")
    assert ttl.status_code == 200
    assert "prov:Entity" in ttl.text

    owl = await client.get("/api/ontology/export/ttl")
    assert owl.status_code == 200
    assert "owl:Class" in owl.text


@pytest.mark.asyncio
async def test_impact_endpoint_reports_orphans(client):
    await _post(client, "/api/ontology/term-types", {"value": "Person"})
    await _post(client, "/api/ontology/confirm")
    await _post(client, "/api/terms", {"standard_name": "Alice", "term_type": "Person"})

    # 检出并删掉 Person，再看影响。
    await _post(client, "/api/ontology/checkout")
    r = await client.delete("/api/ontology/term-types/Person")
    assert r.status_code == 204

    impact = await client.get("/api/ontology/impact")
    assert impact.status_code == 200
    assert impact.json()["removed_term_types"] == ["Person"]
    assert impact.json()["total_orphaned_terms"] == 1
