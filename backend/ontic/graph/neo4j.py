"""Neo4j 图后端。生产默认。

要点（继承 ARCHITECTURE §13）：
- 所有 MERGE/匹配以 `(tenant_id, node_key)` 为键，不是 standard_name。
- 每条查询强制带 tenant_id 过滤，防跨租户泄漏。
- 关系事实物化为 `:REL` 边（谓词存 `predicate` 属性，类型用固定 REL——
  动态关系类型需 APOC，暂不引入）。
- 属性事实物化为主体节点上的动态属性（`SET n += $props`）。
- 驱动延迟构造（不在 import 阶段连库）；测试可注入 `driver` 假实现。
"""

from __future__ import annotations

from datetime import datetime

from ontic.domain.entities import Fact, Term, TermSource


class Neo4jGraphBackend:
    def __init__(self, uri: str, user: str, password: str, *, driver=None) -> None:
        self._uri = uri
        self._user = user
        self._password = password
        self._driver = driver

    def _get_driver(self):
        if self._driver is None:
            from neo4j import AsyncGraphDatabase

            self._driver = AsyncGraphDatabase.driver(self._uri, auth=(self._user, self._password))
        return self._driver

    async def upsert_term(self, term: Term) -> None:
        driver = self._get_driver()
        async with driver.session() as session:
            await session.run(
                """
                MERGE (n:Term {tenant_id: $tenant_id, node_key: $node_key})
                SET n.standard_name = $standard_name,
                    n.term_type = $term_type,
                    n.source = $source,
                    n.extra_properties = $extra_properties,
                    n.created_at = $created_at
                """,
                tenant_id=term.tenant_id,
                node_key=term.node_key,
                standard_name=term.standard_name,
                term_type=term.term_type,
                source=term.source.value,
                extra_properties=term.extra_properties,
                created_at=term.created_at,
            )

    async def write_fact(self, fact: Fact) -> None:
        if fact.object is None:
            return  # 无值的谓词事实不产生图元素
        driver = self._get_driver()
        if isinstance(fact.object, str):
            # 关系事实 → :REL 边。
            async with driver.session() as session:
                await session.run(
                    """
                    MATCH (s:Term {tenant_id: $tenant_id, node_key: $subject})
                    MATCH (o:Term {tenant_id: $tenant_id, node_key: $object})
                    MERGE (s)-[r:REL {fact_id: $fact_id}]->(o)
                    SET r.predicate = $predicate,
                        r.tenant_id = $tenant_id,
                        r.provenance_id = $provenance_id,
                        r.valid_from = $valid_from,
                        r.valid_to = $valid_to
                    """,
                    tenant_id=fact.tenant_id,
                    subject=fact.subject,
                    object=fact.object,
                    fact_id=fact.id,
                    predicate=fact.predicate,
                    provenance_id=fact.provenance_id,
                    valid_from=fact.valid_from.isoformat() if fact.valid_from else None,
                    valid_to=fact.valid_to.isoformat() if fact.valid_to else None,
                )
        else:
            # 属性事实 → 主体节点上的动态属性。
            async with driver.session() as session:
                await session.run(
                    "MERGE (s:Term {tenant_id: $tenant_id, node_key: $subject}) SET s += $props",
                    tenant_id=fact.tenant_id,
                    subject=fact.subject,
                    props={fact.predicate: fact.object},
                )

    async def delete_fact(self, fact_id: str) -> None:
        driver = self._get_driver()
        async with driver.session() as session:
            await session.run(
                "MATCH ()-[r:REL {fact_id: $fact_id}]->() DELETE r",
                fact_id=fact_id,
            )

    # ---- 读 ----

    async def list_terms(self, tenant_id: str) -> list[Term]:
        driver = self._get_driver()
        async with driver.session() as session:
            result = await session.run(
                "MATCH (n:Term {tenant_id: $tenant_id}) "
                "RETURN n.node_key AS node_key, n.standard_name AS standard_name, "
                "n.term_type AS term_type, n.source AS source, "
                "n.extra_properties AS extra_properties, n.created_at AS created_at",
                tenant_id=tenant_id,
            )
            terms: list[Term] = []
            async for record in result:
                terms.append(
                    Term(
                        tenant_id=tenant_id,
                        node_key=record["node_key"],
                        standard_name=record["standard_name"],
                        term_type=record["term_type"],
                        source=TermSource(record["source"] or "unknown"),
                        extra_properties=record["extra_properties"] or {},
                        created_at=record["created_at"],
                    )
                )
            return terms

    async def list_facts(self, tenant_id: str) -> list[Fact]:
        driver = self._get_driver()
        async with driver.session() as session:
            result = await session.run(
                "MATCH (s:Term {tenant_id: $tenant_id})-[r:REL]->(o:Term {tenant_id: $tenant_id}) "
                "RETURN r.fact_id AS fact_id, s.node_key AS subject, "
                "r.predicate AS predicate, o.node_key AS object, "
                "r.provenance_id AS provenance_id, r.valid_from AS valid_from, "
                "r.valid_to AS valid_to",
                tenant_id=tenant_id,
            )
            facts: list[Fact] = []
            async for record in result:
                facts.append(
                    Fact(
                        id=record["fact_id"],
                        tenant_id=tenant_id,
                        subject=record["subject"],
                        predicate=record["predicate"],
                        object=record["object"],
                        provenance_id=record["provenance_id"],
                        valid_from=datetime.fromisoformat(record["valid_from"])
                        if record["valid_from"]
                        else None,
                        valid_to=datetime.fromisoformat(record["valid_to"])
                        if record["valid_to"]
                        else None,
                    )
                )
            return facts

    async def neighbors(
        self, tenant_id: str, node_key: str, depth: int = 1, at: str | None = None
    ) -> list[str]:
        depth = max(1, min(int(depth), 5))
        driver = self._get_driver()
        async with driver.session() as session:
            result = await session.run(
                "MATCH p = (n:Term {tenant_id: $tenant_id, node_key: $node_key})"
                f"-[:REL*1..{depth}]-"
                "(m:Term {tenant_id: $tenant_id}) "
                "WHERE all(r IN relationships(p) WHERE "
                "  ($at IS NULL) OR "
                "  ((r.valid_from IS NULL OR r.valid_from <= $at) AND "
                "   (r.valid_to IS NULL OR r.valid_to >= $at))) "
                "RETURN DISTINCT m.node_key AS node_key",
                tenant_id=tenant_id,
                node_key=node_key,
                at=at,
            )
            return [record["node_key"] async for record in result]

    async def shortest_path(
        self, tenant_id: str, source: str, target: str
    ) -> list[str] | None:
        driver = self._get_driver()
        async with driver.session() as session:
            result = await session.run(
                "MATCH (a:Term {tenant_id: $tenant_id, node_key: $source}), "
                "(b:Term {tenant_id: $tenant_id, node_key: $target}) "
                "MATCH p = shortestPath((a)-[:REL*]-(b)) "
                "RETURN [n IN nodes(p) | n.node_key] AS path",
                tenant_id=tenant_id,
                source=source,
                target=target,
            )
            record = await result.single()
            return record["path"] if record else None
