"""图读 API：节点 / 关系边 / 邻居 / 最短路径，走图后端（拓扑 + 遍历）。

属性事实、双时态、溯源仍以治理镜像为准（`/terms` `/facts` 端点）；这里只服务图拓扑。
"""

from __future__ import annotations

from fastapi import APIRouter, Query

from ontic.api.deps import Graph, TenantId

router = APIRouter(prefix="/graph", tags=["graph"])


@router.get("/terms")
async def list_terms(graph: Graph, tenant_id: TenantId):
    return {"terms": [t.model_dump() for t in await graph.list_terms(tenant_id)]}


@router.get("/facts")
async def list_facts(graph: Graph, tenant_id: TenantId):
    return {"facts": [f.model_dump() for f in await graph.list_facts(tenant_id)]}


@router.get("/neighbors/{node_key}")
async def neighbors(
    node_key: str,
    graph: Graph,
    tenant_id: TenantId,
    depth: int = 1,
    at: str | None = None,
):
    return {
        "node_key": node_key,
        "depth": depth,
        "neighbors": await graph.neighbors(tenant_id, node_key, depth, at),
    }


@router.get("/path")
async def shortest_path(
    graph: Graph,
    tenant_id: TenantId,
    source: str = Query(...),
    target: str = Query(...),
):
    return {"path": await graph.shortest_path(tenant_id, source, target)}
