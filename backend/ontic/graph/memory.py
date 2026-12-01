"""内存图后端——零配置开发与测试用。

数据只活在进程内，进程重启即失。生产用 Neo4j / AGE（见 graph/neo4j.py、graph/age.py）。
读接口在内存里直接做 BFS，是唯一可完整端到端测试的读实现。
"""

from __future__ import annotations

from datetime import datetime

from ontic.domain.entities import Fact, Term, list_facts, list_terms


class MemoryGraphBackend:
    def __init__(self) -> None:
        self._terms: dict[tuple[str, str], Term] = {}
        self._facts: dict[str, Fact] = {}

    # ---- 写 ----

    async def upsert_term(self, term: Term) -> None:
        self._terms[(term.tenant_id, term.node_key)] = term

    async def write_fact(self, fact: Fact) -> None:
        self._facts[fact.id] = fact

    async def delete_fact(self, fact_id: str) -> None:
        self._facts.pop(fact_id, None)

    # ---- 回灌 ----

    async def hydrate(self, conn) -> None:
        """从治理镜像重建内存图。内存后端进程重启即失，启动时从真相源回灌。"""
        self._terms.clear()
        self._facts.clear()
        tenants: set[str] = set()
        for r in await conn.execute_fetchall("SELECT DISTINCT tenant_id FROM terms"):
            tenants.add(r["tenant_id"])
        for r in await conn.execute_fetchall("SELECT DISTINCT tenant_id FROM facts"):
            tenants.add(r["tenant_id"])
        for tid in tenants:
            for t in await list_terms(conn, tid):
                self._terms[(t.tenant_id, t.node_key)] = t
            for f in await list_facts(conn, tid):
                self._facts[f.id] = f

    # ---- 读 ----

    def _relation_facts(self, tenant_id: str, at: str | None = None) -> list[Fact]:
        at_dt = datetime.fromisoformat(at) if at else None
        out: list[Fact] = []
        for f in self._facts.values():
            if f.tenant_id != tenant_id or not isinstance(f.object, str):
                continue
            # 关系事实的 object 必须解析为同租户内的实体 node_key；否则是「字符串属性事实」
            # （如 title/name/status = 字面量），应物化为节点属性而非边。
            if (tenant_id, f.object) not in self._terms:
                continue
            if at_dt is not None:
                if f.valid_from is not None and f.valid_from > at_dt:
                    continue
                if f.valid_to is not None and f.valid_to < at_dt:
                    continue
            out.append(f)
        return out

    def _adjacency(self, tenant_id: str, at: str | None = None) -> dict[str, list[str]]:
        adj: dict[str, list[str]] = {}
        for f in self._relation_facts(tenant_id, at):
            adj.setdefault(f.subject, []).append(f.object)
            adj.setdefault(f.object, []).append(f.subject)
        return adj

    async def list_terms(self, tenant_id: str) -> list[Term]:
        return [t for (tid, _), t in self._terms.items() if tid == tenant_id]

    async def list_facts(self, tenant_id: str) -> list[Fact]:
        return self._relation_facts(tenant_id)

    async def neighbors(
        self, tenant_id: str, node_key: str, depth: int = 1, at: str | None = None
    ) -> list[str]:
        adj = self._adjacency(tenant_id, at)
        visited: set[str] = set()
        frontier = {node_key}
        for _ in range(max(1, depth)):
            nxt: set[str] = set()
            for key in frontier:
                for nb in adj.get(key, []):
                    if nb != node_key and nb not in visited:
                        visited.add(nb)
                        nxt.add(nb)
            frontier = nxt
            if not frontier:
                break
        return sorted(visited)

    async def shortest_path(
        self, tenant_id: str, source: str, target: str
    ) -> list[str] | None:
        if source == target:
            return [source]
        adj = self._adjacency(tenant_id)
        if source not in adj or target not in adj:
            return None

        prev: dict[str, str] = {}
        queue: list[str] = [source]
        seen = {source}
        while queue:
            cur = queue.pop(0)
            for nb in adj.get(cur, []):
                if nb in seen:
                    continue
                seen.add(nb)
                prev[nb] = cur
                if nb == target:
                    path = [target]
                    c = target
                    while c != source:
                        c = prev[c]
                        path.insert(0, c)
                    return path
                queue.append(nb)
        return None
