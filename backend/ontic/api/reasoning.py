"""推理 API：规则 CRUD + 运行推理 + 推导路径查询。"""

from __future__ import annotations

from fastapi import APIRouter, status
from pydantic import BaseModel, Field

from ontic.api.deps import DbConn, TenantId
from ontic.domain import entities
from ontic.reasoning import datalog, rete, sparql
from ontic.reasoning import service as reasoning
from ontic.reasoning.engine import Rule

router = APIRouter(prefix="/reasoning", tags=["reasoning"])


class RuleIn(BaseModel):
    name: str
    head: str
    body: list[str] = Field(default_factory=list)
    description: str | None = None


@router.get("/rules")
async def list_rules(conn: DbConn, tenant_id: TenantId):
    return {"rules": [r.model_dump() for r in await reasoning.list_rules(conn, tenant_id)]}


@router.post("/rules", status_code=status.HTTP_201_CREATED)
async def create_rule(body: RuleIn, conn: DbConn, tenant_id: TenantId):
    rule = Rule(
        tenant_id=tenant_id, name=body.name, head=body.head, body=body.body,
        description=body.description,
    )
    await reasoning.create_rule(conn, rule)
    return rule.model_dump()


@router.delete("/rules/{name}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_rule(name: str, conn: DbConn, tenant_id: TenantId):
    await reasoning.delete_rule(conn, tenant_id, name)


@router.post("/run")
async def run_reasoning(conn: DbConn, tenant_id: TenantId):
    return await reasoning.run_reasoning(conn, tenant_id)


@router.get("/derivations")
async def list_derivations(conn: DbConn, tenant_id: TenantId):
    return {"derivations": await reasoning.list_derivations(conn, tenant_id)}


# ---- 推理广度：Datalog / Rete / SPARQL（纯计算，不落库）----

class DatalogIn(BaseModel):
    program: str


class ReteCondition(BaseModel):
    field: str
    operator: str
    value: object


class ReteRule(BaseModel):
    name: str
    conditions: list[ReteCondition]
    conclusion: str


class ReteIn(BaseModel):
    rules: list[ReteRule]


class SparqlIn(BaseModel):
    query: str


@router.post("/datalog/run")
async def run_datalog(body: DatalogIn, conn: DbConn, tenant_id: TenantId):
    rules = datalog.parse_program(body.program)
    facts = await entities.list_facts(conn, tenant_id)
    results = datalog.evaluate(rules, facts, tenant_id)
    return {
        "derived_count": len(results),
        "derivations": [
            {
                "subject": r.fact.subject,
                "predicate": r.fact.predicate,
                "object": r.fact.object,
                "rule_name": r.rule_name,
                "premises": r.premises,
            }
            for r in results
        ],
    }


@router.post("/rete/match")
async def match_rete(body: ReteIn, conn: DbConn, tenant_id: TenantId):
    terms = await entities.list_terms(conn, tenant_id)
    rules = [
        rete.Rule(
            name=r.name,
            conditions=[
                rete.Condition(field=c.field, operator=c.operator, value=c.value)
                for c in r.conditions
            ],
            conclusion=r.conclusion,
        )
        for r in body.rules
    ]
    return {"matches": rete.match_rules(rules, terms)}


@router.post("/sparql")
async def run_sparql(body: SparqlIn, conn: DbConn, tenant_id: TenantId):
    terms = await entities.list_terms(conn, tenant_id)
    facts = await entities.list_facts(conn, tenant_id)
    return sparql.run_sparql(terms, facts, body.query)
