"""路由聚合。

各业务路由按 Roadmap 分阶段接入；P1 已挂：租户、本体、实体/事实、溯源/导出。
"""

from __future__ import annotations

from fastapi import APIRouter

from ontic.api import (
    accounts,
    actions,
    apps,
    audit,
    auth,
    chat,
    conflicts,
    decisions,
    documents,
    entities,
    etl,
    extraction,
    graph,
    ontology,
    owl,
    provenance,
    reasoning,
    resolution,
    stt,
    system,
    temporal,
    tenants,
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(accounts.router)
api_router.include_router(audit.router)
api_router.include_router(system.router)
api_router.include_router(tenants.router)
api_router.include_router(documents.router)
api_router.include_router(etl.router)
api_router.include_router(owl.router)
api_router.include_router(apps.router)
api_router.include_router(extraction.router)
api_router.include_router(chat.router)
api_router.include_router(stt.router)
api_router.include_router(ontology.router)
api_router.include_router(entities.router)
api_router.include_router(provenance.router)
api_router.include_router(reasoning.router)
api_router.include_router(graph.router)
api_router.include_router(decisions.router)
api_router.include_router(conflicts.router)
api_router.include_router(resolution.router)
api_router.include_router(temporal.router)
api_router.include_router(actions.router)
