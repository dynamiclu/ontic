"""决策智能：一等决策对象 + 因果链 + 合规门禁。

移植自 semantica 的 Decision Intelligence，落到 ontic 的多租户 / PROV-O 溯源模型上：
- 决策是一等对象（不是日志行）：带 category / scenario / reasoning / outcome /
  confidence / decision_maker / metadata。
- 因果链：CAUSED / INFLUENCED / PRECEDENT_FOR 三种有向关系（source → target）。
  `trace_decision_chain` 追溯因果祖先，`analyze_decision_impact` 看下游影响。
- 确定性：链/影响/合规判断全部用确定性代码算，不依赖 LLM。
"""

from __future__ import annotations

import enum
import json
import uuid
from datetime import UTC, datetime

import aiosqlite
from pydantic import BaseModel, Field

from ontic.domain.ontology import ValidationError


def new_id() -> str:
    return uuid.uuid4().hex


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _loads(text, default):
    try:
        return json.loads(text) if text else default
    except json.JSONDecodeError:
        return default


class DecisionLinkType(enum.StrEnum):
    caused = "CAUSED"
    influenced = "INFLUENCED"
    precedent_for = "PRECEDENT_FOR"


class Decision(BaseModel):
    """一条决策记录——可追溯、可审计、可被监管问「为什么」。"""

    id: str = Field(default_factory=new_id)
    tenant_id: str
    category: str
    scenario: str = ""
    reasoning: str = ""
    outcome: str
    confidence: float | None = None  # 0..1，可空（未度量即不假装有分数）
    decision_maker: str | None = None
    metadata: dict = Field(default_factory=dict)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    provenance_id: str | None = None


class DecisionLink(BaseModel):
    """决策之间的因果/影响/先例关系。source → target。"""

    id: str = Field(default_factory=new_id)
    tenant_id: str
    source_decision: str
    target_decision: str
    relationship_type: DecisionLinkType
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


def _validate_decision(decision: Decision) -> None:
    if not (decision.category or "").strip():
        raise ValidationError("决策 category 不能为空")
    if not (decision.outcome or "").strip():
        raise ValidationError("决策 outcome 不能为空")
    if decision.confidence is not None and not (0 <= decision.confidence <= 1):
        raise ValidationError(f"confidence 必须在 [0,1]，得到 {decision.confidence!r}")


def _row_to_decision(r: aiosqlite.Row) -> Decision:
    return Decision(
        id=r["id"],
        tenant_id=r["tenant_id"],
        category=r["category"],
        scenario=r["scenario"],
        reasoning=r["reasoning"],
        outcome=r["outcome"],
        confidence=r["confidence"],
        decision_maker=r["decision_maker"],
        metadata=_loads(r["metadata"], {}),
        recorded_at=datetime.fromisoformat(r["recorded_at"]),
        provenance_id=r["provenance_id"],
    )


def _row_to_link(r: aiosqlite.Row) -> DecisionLink:
    return DecisionLink(
        id=r["id"],
        tenant_id=r["tenant_id"],
        source_decision=r["source_decision"],
        target_decision=r["target_decision"],
        relationship_type=r["relationship_type"],
        recorded_at=datetime.fromisoformat(r["recorded_at"]),
    )


# ---- 决策 CRUD ----

async def record_decision(conn: aiosqlite.Connection, decision: Decision) -> str:
    _validate_decision(decision)
    await conn.execute(
        """
        INSERT INTO decisions
            (id, tenant_id, category, scenario, reasoning, outcome, confidence,
             decision_maker, metadata, recorded_at, provenance_id)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            decision.id,
            decision.tenant_id,
            decision.category,
            decision.scenario,
            decision.reasoning,
            decision.outcome,
            decision.confidence,
            decision.decision_maker,
            _dumps(decision.metadata),
            decision.recorded_at.isoformat(),
            decision.provenance_id,
        ),
    )
    await conn.commit()
    return decision.id


async def list_decisions(
    conn: aiosqlite.Connection, tenant_id: str, category: str | None = None
) -> list[Decision]:
    if category is None:
        rows = await conn.execute_fetchall(
            "SELECT * FROM decisions WHERE tenant_id = ? ORDER BY recorded_at", (tenant_id,)
        )
    else:
        rows = await conn.execute_fetchall(
            "SELECT * FROM decisions WHERE tenant_id = ? AND category = ? ORDER BY recorded_at",
            (tenant_id, category),
        )
    return [_row_to_decision(r) for r in rows]


async def get_decision(
    conn: aiosqlite.Connection, tenant_id: str, decision_id: str
) -> Decision | None:
    cursor = await conn.execute(
        "SELECT * FROM decisions WHERE tenant_id = ? AND id = ?", (tenant_id, decision_id)
    )
    r = await cursor.fetchone()
    return _row_to_decision(r) if r else None


# ---- 因果链 ----

async def list_links(conn: aiosqlite.Connection, tenant_id: str) -> list[DecisionLink]:
    rows = await conn.execute_fetchall(
        "SELECT * FROM decision_links WHERE tenant_id = ? ORDER BY recorded_at", (tenant_id,)
    )
    return [_row_to_link(r) for r in rows]


async def add_causal_relationship(conn: aiosqlite.Connection, link: DecisionLink) -> None:
    if link.source_decision == link.target_decision:
        raise ValidationError("决策不能与自己构成因果链")
    if await get_decision(conn, link.tenant_id, link.source_decision) is None:
        raise ValidationError(f"源决策 {link.source_decision!r} 不存在")
    if await get_decision(conn, link.tenant_id, link.target_decision) is None:
        raise ValidationError(f"目标决策 {link.target_decision!r} 不存在")

    await conn.execute(
        """
        INSERT OR IGNORE INTO decision_links
            (id, tenant_id, source_decision, target_decision, relationship_type, recorded_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            link.id,
            link.tenant_id,
            link.source_decision,
            link.target_decision,
            link.relationship_type.value,
            link.recorded_at.isoformat(),
        ),
    )
    await conn.commit()


async def _chain_view(
    conn: aiosqlite.Connection, tenant_id: str, decision_id: str, node_ids: set[str]
) -> dict:
    links = await list_links(conn, tenant_id)
    decisions = [d for d in await list_decisions(conn, tenant_id) if d.id in node_ids]
    induced = [
        {
            "source": link.source_decision,
            "target": link.target_decision,
            "relationship_type": link.relationship_type.value,
        }
        for link in links
        if link.source_decision in node_ids and link.target_decision in node_ids
    ]
    return {
        "decision_id": decision_id,
        "nodes": [d.model_dump() for d in decisions],
        "links": induced,
    }


async def trace_decision_chain(
    conn: aiosqlite.Connection, tenant_id: str, decision_id: str
) -> dict:
    """追溯决策的完整因果祖先（回退到根因）。"""
    if await get_decision(conn, tenant_id, decision_id) is None:
        raise ValidationError(f"决策 {decision_id!r} 不存在")
    links = await list_links(conn, tenant_id)
    ancestors: set[str] = {decision_id}
    queue = [decision_id]
    while queue:
        cur = queue.pop(0)
        for link in links:
            if link.target_decision == cur and link.source_decision not in ancestors:
                ancestors.add(link.source_decision)
                queue.append(link.source_decision)
    return await _chain_view(conn, tenant_id, decision_id, ancestors)


async def analyze_decision_impact(
    conn: aiosqlite.Connection, tenant_id: str, decision_id: str
) -> dict:
    """看一条决策的下游影响地图（它影响了谁，层层扩散）。"""
    if await get_decision(conn, tenant_id, decision_id) is None:
        raise ValidationError(f"决策 {decision_id!r} 不存在")
    links = await list_links(conn, tenant_id)
    descendants: set[str] = {decision_id}
    queue = [decision_id]
    while queue:
        cur = queue.pop(0)
        for link in links:
            if link.source_decision == cur and link.target_decision not in descendants:
                descendants.add(link.target_decision)
                queue.append(link.target_decision)
    return await _chain_view(conn, tenant_id, decision_id, descendants)


# ---- 合规门禁（确定性）----

def check_decision_rules(
    *,
    outcome: str = "",
    confidence: float | None = None,
    decision_maker: str | None = None,
    min_confidence: float = 0.7,
    allowed_outcomes: set[str] | None = None,
) -> dict:
    """确定性策略门禁：不依赖 LLM。返回 {compliant, violations}。"""
    violations: list[str] = []
    if confidence is not None and confidence < min_confidence:
        violations.append(f"confidence {confidence} < {min_confidence}")
    if not (decision_maker or "").strip():
        violations.append("decision_maker 缺失")
    if allowed_outcomes is not None and outcome not in allowed_outcomes:
        violations.append(f"outcome {outcome!r} 不在允许集合 {sorted(allowed_outcomes)}")
    return {"compliant": not violations, "violations": violations}
