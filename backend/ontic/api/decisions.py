"""决策智能 API：决策 CRUD + 因果链 + 合规门禁 + PROV-O 导出。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from ontic.api.deps import DbConn, TenantId
from ontic.domain import decisions as dsvc
from ontic.provenance import export as prov_export
from ontic.provenance import store as prov_store
from ontic.provenance.model import ProvenanceKind, ProvenanceRecord

router = APIRouter(prefix="/decisions", tags=["decisions"])


class DecisionIn(BaseModel):
    category: str
    outcome: str
    scenario: str = ""
    reasoning: str = ""
    confidence: float | None = None
    decision_maker: str | None = None
    metadata: dict = Field(default_factory=dict)


class LinkIn(BaseModel):
    source_decision: str
    target_decision: str
    relationship_type: str


class CheckRulesIn(BaseModel):
    outcome: str = ""
    confidence: float | None = None
    decision_maker: str | None = None
    min_confidence: float = 0.7
    allowed_outcomes: list[str] | None = None


@router.post("", status_code=status.HTTP_201_CREATED)
async def record_decision(body: DecisionIn, conn: DbConn, tenant_id: TenantId):
    prov = ProvenanceRecord(
        id=dsvc.new_id(), tenant_id=tenant_id, kind=ProvenanceKind.decision,
        attributed_to=body.decision_maker, generated_by="api:record_decision",
    )
    decision = dsvc.Decision(
        tenant_id=tenant_id, category=body.category, outcome=body.outcome,
        scenario=body.scenario, reasoning=body.reasoning, confidence=body.confidence,
        decision_maker=body.decision_maker, metadata=body.metadata, provenance_id=prov.id,
    )
    decision_id = await dsvc.record_decision(conn, decision)
    await prov_store.insert_provenance(conn, prov)
    return {"decision_id": decision_id, "provenance_id": prov.id}


@router.get("")
async def list_decisions(conn: DbConn, tenant_id: TenantId, category: str | None = None):
    decisions = await dsvc.list_decisions(conn, tenant_id, category)
    return {"decisions": [d.model_dump() for d in decisions]}


@router.post("/links", status_code=status.HTTP_201_CREATED)
async def add_causal_link(body: LinkIn, conn: DbConn, tenant_id: TenantId):
    link = dsvc.DecisionLink(
        tenant_id=tenant_id, source_decision=body.source_decision,
        target_decision=body.target_decision, relationship_type=body.relationship_type,
    )
    await dsvc.add_causal_relationship(conn, link)
    return link.model_dump()


@router.post("/check-rules")
async def check_rules(body: CheckRulesIn):
    return dsvc.check_decision_rules(
        outcome=body.outcome,
        confidence=body.confidence,
        decision_maker=body.decision_maker,
        min_confidence=body.min_confidence,
        allowed_outcomes=set(body.allowed_outcomes) if body.allowed_outcomes else None,
    )


@router.get("/export/prov", response_class=PlainTextResponse)
async def export_prov(conn: DbConn, tenant_id: TenantId):
    decisions = await dsvc.list_decisions(conn, tenant_id)
    links = await dsvc.list_links(conn, tenant_id)
    return prov_export.export_decisions(decisions, links)


@router.get("/{decision_id}")
async def get_decision(decision_id: str, conn: DbConn, tenant_id: TenantId):
    decision = await dsvc.get_decision(conn, tenant_id, decision_id)
    if decision is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="decision not found")
    return decision.model_dump()


@router.get("/{decision_id}/chain")
async def trace_chain(decision_id: str, conn: DbConn, tenant_id: TenantId):
    return await dsvc.trace_decision_chain(conn, tenant_id, decision_id)


@router.get("/{decision_id}/impact")
async def analyze_impact(decision_id: str, conn: DbConn, tenant_id: TenantId):
    return await dsvc.analyze_decision_impact(conn, tenant_id, decision_id)
