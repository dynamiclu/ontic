"""图读接口：内存后端 round-trip + BFS 邻居/最短路径 + API 端点。"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from ontic.domain.entities import Fact, Term
from ontic.graph.memory import MemoryGraphBackend


async def _seed(backend: MemoryGraphBackend) -> str:
    tenant = "t1"
    for name in ["A", "B", "C", "D"]:
        await backend.upsert_term(
            Term(tenant_id=tenant, node_key=name, standard_name=name, term_type="Place")
        )
    for fid, s, o in [("f1", "A", "B"), ("f2", "B", "C"), ("f3", "C", "D")]:
        await backend.write_fact(
            Fact(id=fid, tenant_id=tenant, subject=s, predicate="R", object=o)
        )
    # 属性事实：不算图边。
    await backend.write_fact(
        Fact(id="f4", tenant_id=tenant, subject="A", predicate="HAS_AGE", object=30)
    )
    return tenant


@pytest.mark.asyncio
async def test_memory_list_terms_and_facts():
    backend = MemoryGraphBackend()
    tenant = await _seed(backend)
    assert {t.node_key for t in await backend.list_terms(tenant)} == {"A", "B", "C", "D"}
    assert {f.id for f in await backend.list_facts(tenant)} == {"f1", "f2", "f3"}


@pytest.mark.asyncio
async def test_memory_neighbors_depth():
    backend = MemoryGraphBackend()
    tenant = await _seed(backend)
    assert await backend.neighbors(tenant, "A", depth=1) == ["B"]
    assert await backend.neighbors(tenant, "A", depth=2) == ["B", "C"]
    assert await backend.neighbors(tenant, "A", depth=5) == ["B", "C", "D"]


@pytest.mark.asyncio
async def test_memory_neighbors_time_aware():
    backend = MemoryGraphBackend()
    tenant = "t1"
    for name in ["A", "B", "C"]:
        await backend.upsert_term(
            Term(tenant_id=tenant, node_key=name, standard_name=name, term_type="Place")
        )
    jan = datetime(2020, 1, 1, tzinfo=UTC)
    jun = datetime(2020, 6, 1, tzinfo=UTC)
    # A-B 有效 [Jan, Jun]；B-C 有效 [Jun, +∞)
    await backend.write_fact(
        Fact(id="f1", tenant_id=tenant, subject="A", predicate="R", object="B",
             valid_from=jan, valid_to=jun)
    )
    await backend.write_fact(
        Fact(id="f2", tenant_id=tenant, subject="B", predicate="R", object="C",
             valid_from=jun, valid_to=None)
    )

    # Jan 时只有 A-B 有效 → A 的邻居只有 B。
    assert await backend.neighbors(tenant, "A", depth=2, at=jan.isoformat()) == ["B"]
    # Jun 时 A-B 与 B-C 都有效 → A 的 2 跳邻居 B、C。
    assert await backend.neighbors(tenant, "A", depth=2, at=jun.isoformat()) == ["B", "C"]


@pytest.mark.asyncio
async def test_memory_shortest_path():
    backend = MemoryGraphBackend()
    tenant = await _seed(backend)
    assert await backend.shortest_path(tenant, "A", "D") == ["A", "B", "C", "D"]
    assert await backend.shortest_path(tenant, "A", "A") == ["A"]
    assert await backend.shortest_path(tenant, "A", "Z") is None


@pytest.mark.asyncio
async def test_memory_hydrate_from_mirror(conn):
    from ontic.domain import ontology as onto
    from ontic.domain.entities import Term, upsert_term

    await onto.create_term_type(conn, onto.TermType(tenant_id="t1", value="Person"))
    await conn.execute(
        "UPDATE ontology_term_types SET status='confirmed' WHERE tenant_id='t1' AND value='Person'"
    )
    await conn.commit()
    await upsert_term(conn, Term(tenant_id="t1", standard_name="Alice", term_type="Person"))

    backend = MemoryGraphBackend()
    await backend.hydrate(conn)
    assert [t.node_key for t in await backend.list_terms("t1")] == ["Alice"]


@pytest.mark.asyncio
async def test_graph_read_api(client):
    await client.post("/api/ontology/term-types", json={"value": "Place"})
    await client.post("/api/ontology/relation-types", json={"relation_type": "R"})
    await client.post("/api/ontology/confirm")
    for name in ["A", "B", "C"]:
        await client.post("/api/terms", json={"standard_name": name, "term_type": "Place"})
    await client.post("/api/facts", json={"subject": "A", "predicate": "R", "object": "B"})
    await client.post("/api/facts", json={"subject": "B", "predicate": "R", "object": "C"})

    terms = (await client.get("/api/graph/terms")).json()["terms"]
    assert {t["node_key"] for t in terms} == {"A", "B", "C"}

    facts = (await client.get("/api/graph/facts")).json()["facts"]
    assert {f["predicate"] for f in facts} == {"R"}

    path_resp = await client.get("/api/graph/path", params={"source": "A", "target": "C"})
    path = path_resp.json()["path"]
    assert path == ["A", "B", "C"]

    nb = (await client.get("/api/graph/neighbors/A", params={"depth": 2})).json()["neighbors"]
    assert set(nb) == {"B", "C"}
