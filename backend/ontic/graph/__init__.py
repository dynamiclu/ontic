"""图后端：内存假实现（零配置开发/测试）与 Neo4j / AGE 驱动。

通过 `get_graph_backend()` 取单例，业务代码面向 `GraphBackend` 协议。
Neo4j / AGE 驱动已落地（关系事实 → :REL 边，属性事实 → 节点动态属性），
但未在真实实例上联调，生产接入时需补集成测试。
"""

from __future__ import annotations

from functools import lru_cache

from ontic.config import get_settings
from ontic.graph.base import GraphBackend
from ontic.graph.memory import MemoryGraphBackend


@lru_cache
def get_graph_backend() -> GraphBackend:
    """按配置返回图后端单例。写通镜像：terms/facts 的写操作同步到这里。"""
    name = get_settings().graph_backend
    if name == "memory":
        return MemoryGraphBackend()
    if name == "neo4j":
        from ontic.graph.neo4j import Neo4jGraphBackend

        s = get_settings()
        return Neo4jGraphBackend(s.neo4j_uri, s.neo4j_user, s.neo4j_password)
    if name == "age":
        from ontic.graph.age import AgeGraphBackend

        return AgeGraphBackend(get_settings().age_dsn)
    raise ValueError(f"未知图后端: {name!r}")
