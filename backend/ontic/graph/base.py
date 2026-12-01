"""图后端抽象。

业务代码只面向 `GraphBackend` 协议，不 import 具体驱动——本地开发用内存假实现，
生产切 Neo4j 或 Apache AGE 不改业务代码。

读接口返回**拓扑投影**（节点 + 关系边）。属性事实、双时态、溯源以治理镜像（SQLite/PG）为准；
图后端负责拓扑与遍历（邻居、最短路径），这是它相对关系表的优势。
"""

from __future__ import annotations

from typing import Protocol

from ontic.domain.entities import Fact, Term


class GraphBackend(Protocol):
    # ---- 写 ----

    async def upsert_term(self, term: Term) -> None:
        """按 node_key 幂等 upsert（真 upsert 语义，不是「创建 xor 更新」）。"""
        ...

    async def write_fact(self, fact: Fact) -> None:
        """写一条事实：关系事实物化为边，属性事实物化为节点属性。"""
        ...

    async def delete_fact(self, fact_id: str) -> None:
        ...

    # ---- 读（拓扑 + 遍历）----

    async def list_terms(self, tenant_id: str) -> list[Term]:
        """全部节点（实体）。"""
        ...

    async def list_facts(self, tenant_id: str) -> list[Fact]:
        """全部关系事实（边）。属性事实不在此列——见模块 docstring。"""
        ...

    async def neighbors(
        self, tenant_id: str, node_key: str, depth: int = 1, at: str | None = None
    ) -> list[str]:
        """node_key 在 depth 跳内的邻居 node_key（不含自身）。

        `at`（ISO-8601）非空时只走该时刻仍有效的关系边。
        """
        ...

    async def shortest_path(
        self, tenant_id: str, source: str, target: str
    ) -> list[str] | None:
        """source → target 的最短 node_key 序列（含两端）；不可达返回 None。"""
        ...
