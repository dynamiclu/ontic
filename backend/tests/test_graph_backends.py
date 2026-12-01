"""图后端驱动：用假 driver/connection 验证 Cypher 与参数（无真实 Neo4j/AGE 环境）。"""

from __future__ import annotations

import pytest

from ontic.domain.entities import Fact, Term, TermSource
from ontic.graph.age import AgeGraphBackend
from ontic.graph.neo4j import Neo4jGraphBackend


class FakeResult:
    def __init__(self, records=()) -> None:
        self._records = list(records)

    def __aiter__(self):
        self._it = iter(self._records)
        return self

    async def __anext__(self):
        try:
            return next(self._it)
        except StopIteration:
            raise StopAsyncIteration from None

    async def single(self):
        return self._records[0] if self._records else None


class FakeNeo4jSession:
    def __init__(self) -> None:
        self.queries: list[tuple[str, dict]] = []

    async def run(self, query: str, **params) -> FakeResult:
        self.queries.append((query, params))
        return FakeResult()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args) -> bool:
        return False


class FakeNeo4jDriver:
    def __init__(self) -> None:
        self.sessions: list[FakeNeo4jSession] = []

    def session(self) -> FakeNeo4jSession:
        s = FakeNeo4jSession()
        self.sessions.append(s)
        return s


class FakeAgeConn:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple]] = []

    async def execute(self, sql: str, params: tuple | None = None) -> None:
        self.calls.append((sql, params or ()))


@pytest.mark.asyncio
async def test_neo4j_upsert_term_merges_by_tenant_and_node_key():
    driver = FakeNeo4jDriver()
    backend = Neo4jGraphBackend("bolt://x", "u", "p", driver=driver)
    await backend.upsert_term(
        Term(tenant_id="t1", node_key="k1", standard_name="Alice", term_type="Person",
             source=TermSource.manual)
    )

    query, params = driver.sessions[0].queries[0]
    assert "MERGE (n:Term {tenant_id: $tenant_id, node_key: $node_key})" in query
    assert params["tenant_id"] == "t1"
    assert params["node_key"] == "k1"
    assert params["standard_name"] == "Alice"


@pytest.mark.asyncio
async def test_neo4j_write_relation_fact_merges_edge():
    driver = FakeNeo4jDriver()
    backend = Neo4jGraphBackend("bolt://x", "u", "p", driver=driver)
    await backend.write_fact(
        Fact(id="f1", tenant_id="t1", subject="Alice", predicate="KNOWS", object="Bob")
    )

    query, params = driver.sessions[0].queries[0]
    assert "MERGE (s)-[r:REL {fact_id: $fact_id}]->(o)" in query
    assert params["predicate"] == "KNOWS"
    assert params["subject"] == "Alice" and params["object"] == "Bob"


@pytest.mark.asyncio
async def test_neo4j_write_property_fact_sets_node_property():
    driver = FakeNeo4jDriver()
    backend = Neo4jGraphBackend("bolt://x", "u", "p", driver=driver)
    await backend.write_fact(
        Fact(id="f2", tenant_id="t1", subject="Alice", predicate="HAS_AGE", object=30)
    )

    query, params = driver.sessions[0].queries[0]
    assert "SET s += $props" in query
    assert params["props"] == {"HAS_AGE": 30}


@pytest.mark.asyncio
async def test_neo4j_delete_fact_deletes_edge():
    driver = FakeNeo4jDriver()
    backend = Neo4jGraphBackend("bolt://x", "u", "p", driver=driver)
    await backend.delete_fact("f1")

    query, params = driver.sessions[0].queries[0]
    assert "DELETE r" in query
    assert params["fact_id"] == "f1"


@pytest.mark.asyncio
async def test_age_backend_runs_cypher_through_ag_catalog():
    conn = FakeAgeConn()
    backend = AgeGraphBackend("postgresql://x", graph_name="kb", conn=conn)
    await backend.upsert_term(
        Term(tenant_id="t1", node_key="k1", standard_name="Alice", term_type="Person",
             source=TermSource.manual)
    )

    sql, params = conn.calls[0]
    assert "ag_catalog.cypher(%s, %s, %s)" in sql
    graph_name, cypher, params_json = params
    assert graph_name == "kb"
    assert "MERGE (n:Term {tenant_id: $tenant_id, node_key: $node_key})" in cypher
    assert '"tenant_id"' in params_json


@pytest.mark.asyncio
async def test_age_backend_relation_fact():
    conn = FakeAgeConn()
    backend = AgeGraphBackend("postgresql://x", conn=conn)
    await backend.write_fact(
        Fact(id="f1", tenant_id="t1", subject="A", predicate="KNOWS", object="B")
    )

    _, (_, cypher, _) = conn.calls[0]
    assert "MERGE (s)-[r:REL {fact_id: $fact_id}]->(o)" in cypher


@pytest.mark.asyncio
async def test_neo4j_list_terms_cypher():
    driver = FakeNeo4jDriver()
    backend = Neo4jGraphBackend("bolt://x", "u", "p", driver=driver)
    await backend.list_terms("t1")
    query, params = driver.sessions[0].queries[0]
    assert "MATCH (n:Term {tenant_id: $tenant_id})" in query
    assert params["tenant_id"] == "t1"


@pytest.mark.asyncio
async def test_neo4j_neighbors_uses_hop_depth():
    driver = FakeNeo4jDriver()
    backend = Neo4jGraphBackend("bolt://x", "u", "p", driver=driver)
    await backend.neighbors("t1", "A", depth=2)
    query, _ = driver.sessions[0].queries[0]
    assert ":REL*1..2" in query


@pytest.mark.asyncio
async def test_neo4j_neighbors_time_filter():
    driver = FakeNeo4jDriver()
    backend = Neo4jGraphBackend("bolt://x", "u", "p", driver=driver)
    await backend.neighbors("t1", "A", depth=2, at="2020-01-01T00:00:00+00:00")
    query, params = driver.sessions[0].queries[0]
    assert "r.valid_from" in query and "r.valid_to" in query
    assert params["at"] == "2020-01-01T00:00:00+00:00"


@pytest.mark.asyncio
async def test_neo4j_shortest_path_cypher():
    driver = FakeNeo4jDriver()
    backend = Neo4jGraphBackend("bolt://x", "u", "p", driver=driver)
    await backend.shortest_path("t1", "A", "B")
    query, params = driver.sessions[0].queries[0]
    assert "shortestPath" in query
    assert params["source"] == "A" and params["target"] == "B"


@pytest.mark.asyncio
async def test_age_list_facts_uses_collect():
    conn = FakeAgeConn()
    backend = AgeGraphBackend("postgresql://x", conn=conn)
    await backend.list_facts("t1")
    sql, (graph_name, cypher, _) = conn.calls[0]
    assert "ag_catalog.cypher" in sql
    assert "collect(" in cypher
    assert "MATCH (s:Term" in cypher
    assert graph_name == "ontic"
