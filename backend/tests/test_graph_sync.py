"""写通镜像：terms/facts 的 API 写操作同步到图后端（默认内存实现）。"""

from __future__ import annotations

import pytest

TENANT = "tenant-a"


async def _post(client, path: str, body: dict | None = None):
    return await client.post(path, json=body)


@pytest.mark.asyncio
async def test_term_and_fact_sync_to_graph(client, graph_backend):
    await _post(client, "/api/ontology/term-types", {"value": "Person"})
    await _post(client, "/api/ontology/relation-types", {"relation_type": "KNOWS"})
    await _post(client, "/api/ontology/confirm")

    r = await _post(client, "/api/terms", {"standard_name": "Alice", "term_type": "Person"})
    assert r.status_code == 201
    node_key = r.json()["node_key"]
    assert graph_backend._terms[(TENANT, node_key)].standard_name == "Alice"

    await _post(client, "/api/terms", {"standard_name": "Bob", "term_type": "Person"})
    r = await _post(
        client, "/api/facts", {"subject": "Alice", "predicate": "KNOWS", "object": "Bob"}
    )
    assert r.status_code == 201
    assert len(graph_backend._facts) == 1
    fact = next(iter(graph_backend._facts.values()))
    assert (fact.subject, fact.predicate, fact.object) == ("Alice", "KNOWS", "Bob")
