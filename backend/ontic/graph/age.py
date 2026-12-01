"""Apache AGE 图后端。走 PostgreSQL 协议（psycopg async），Cypher 经 `ag_catalog.cypher()` 执行。

适合想统一关系库与图库的部署（少一个 Neo4j 实例）。

注意：
- 需提前在 AGE 里 `SELECT create_graph('<graph_name>')` 建图；本驱动不自动建图。
- 未在真实 AGE 实例上联调（本地无环境）；Cypher 走 openCypher 子集，语义与 Neo4j 后端一致。
- 读接口用 `RETURN collect(...)` 收敛成单个 agtype 值，再按 JSON 解析——agtype 是 JSON 超集，
  简单标量/数组可直接 `json.loads`；含边/顶点对象的复杂返回需真实实例联调后再补适配。
"""

from __future__ import annotations

import json
from datetime import datetime

from ontic.domain.entities import Fact, Term, TermSource


class AgeGraphBackend:
    def __init__(self, dsn: str, *, graph_name: str = "ontic", conn=None) -> None:
        self._dsn = dsn
        self._graph_name = graph_name
        self._conn = conn  # 测试注入

    async def _get_conn(self):
        if self._conn is None:
            import psycopg

            self._conn = await psycopg.AsyncConnection.connect(self._dsn, autocommit=True)
        return self._conn

    async def _query(self, cypher: str, params: dict):
        conn = await self._get_conn()
        return await conn.execute(
            "SELECT * FROM ag_catalog.cypher(%s, %s, %s) AS (v agtype)",
            (self._graph_name, cypher, json.dumps(params)),
        )

    async def _query_value(self, cypher: str, params: dict):
        rows = await self._query(cypher, params)
        if rows is None:
            return None
        async for row in rows:
            try:
                return json.loads(row[0])
            except (TypeError, json.JSONDecodeError):
                return None
        return None

    # ---- 写 ----

    async def upsert_term(self, term: Term) -> None:
        await self._query(
            """
            MERGE (n:Term {tenant_id: $tenant_id, node_key: $node_key})
            SET n.standard_name = $standard_name,
                n.term_type = $term_type,
                n.source = $source,
                n.extra_properties = $extra_properties,
                n.created_at = $created_at
            """,
            {
                "tenant_id": term.tenant_id,
                "node_key": term.node_key,
                "standard_name": term.standard_name,
                "term_type": term.term_type,
                "source": term.source.value,
                "extra_properties": term.extra_properties,
                "created_at": term.created_at,
            },
        )

    async def write_fact(self, fact: Fact) -> None:
        if fact.object is None:
            return
        if isinstance(fact.object, str):
            await self._query(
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
                {
                    "tenant_id": fact.tenant_id,
                    "subject": fact.subject,
                    "object": fact.object,
                    "fact_id": fact.id,
                    "predicate": fact.predicate,
                    "provenance_id": fact.provenance_id,
                    "valid_from": fact.valid_from.isoformat() if fact.valid_from else None,
                    "valid_to": fact.valid_to.isoformat() if fact.valid_to else None,
                },
            )
        else:
            await self._query(
                "MERGE (s:Term {tenant_id: $tenant_id, node_key: $subject}) SET s += $props",
                {
                    "tenant_id": fact.tenant_id,
                    "subject": fact.subject,
                    "props": {fact.predicate: fact.object},
                },
            )

    async def delete_fact(self, fact_id: str) -> None:
        await self._query(
            "MATCH ()-[r:REL {fact_id: $fact_id}]->() DELETE r",
            {"fact_id": fact_id},
        )

    # ---- 读 ----

    async def list_terms(self, tenant_id: str) -> list[Term]:
        val = await self._query_value(
            """
            MATCH (n:Term {tenant_id: $tenant_id})
            RETURN collect({
                node_key: n.node_key, standard_name: n.standard_name,
                term_type: n.term_type, source: n.source,
                extra_properties: n.extra_properties, created_at: n.created_at
            })
            """,
            {"tenant_id": tenant_id},
        )
        terms: list[Term] = []
        for item in val or []:
            terms.append(
                Term(
                    tenant_id=tenant_id,
                    node_key=item["node_key"],
                    standard_name=item["standard_name"],
                    term_type=item["term_type"],
                    source=TermSource(item["source"] or "unknown"),
                    extra_properties=item["extra_properties"] or {},
                    created_at=item.get("created_at"),
                )
            )
        return terms

    async def list_facts(self, tenant_id: str) -> list[Fact]:
        val = await self._query_value(
            """
            MATCH (s:Term {tenant_id: $tenant_id})-[r:REL]->(o:Term {tenant_id: $tenant_id})
            RETURN collect({
                fact_id: r.fact_id, subject: s.node_key, predicate: r.predicate,
                object: o.node_key, provenance_id: r.provenance_id,
                valid_from: r.valid_from, valid_to: r.valid_to
            })
            """,
            {"tenant_id": tenant_id},
        )
        facts: list[Fact] = []
        for item in val or []:
            facts.append(
                Fact(
                    id=item["fact_id"],
                    tenant_id=tenant_id,
                    subject=item["subject"],
                    predicate=item["predicate"],
                    object=item["object"],
                    provenance_id=item.get("provenance_id"),
                    valid_from=datetime.fromisoformat(item["valid_from"])
                    if item.get("valid_from")
                    else None,
                    valid_to=datetime.fromisoformat(item["valid_to"])
                    if item.get("valid_to")
                    else None,
                )
            )
        return facts

    async def neighbors(
        self, tenant_id: str, node_key: str, depth: int = 1, at: str | None = None
    ) -> list[str]:
        depth = max(1, min(int(depth), 5))
        val = await self._query_value(
            "MATCH p = (n:Term {tenant_id: $tenant_id, node_key: $node_key})"
            f"-[:REL*1..{depth}]-"
            "(m:Term {tenant_id: $tenant_id}) "
            "WHERE all(r IN relationships(p) WHERE "
            "  ($at IS NULL) OR "
            "  ((r.valid_from IS NULL OR r.valid_from <= $at) AND "
            "   (r.valid_to IS NULL OR r.valid_to >= $at))) "
            "RETURN collect(DISTINCT m.node_key)",
            {"tenant_id": tenant_id, "node_key": node_key, "at": at},
        )
        return val if isinstance(val, list) else []

    async def shortest_path(
        self, tenant_id: str, source: str, target: str
    ) -> list[str] | None:
        val = await self._query_value(
            "MATCH (a:Term {tenant_id: $tenant_id, node_key: $source}), "
            "(b:Term {tenant_id: $tenant_id, node_key: $target}) "
            "MATCH p = shortestPath((a)-[:REL*]-(b)) "
            "RETURN [n IN nodes(p) | n.node_key]",
            {"tenant_id": tenant_id, "source": source, "target": target},
        )
        return val if isinstance(val, list) else None
