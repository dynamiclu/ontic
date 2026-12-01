"""推理领域服务：规则 CRUD + 运行推理 + 推导路径查询。

「重算并替换」的真值维护：
- `run_reasoning` 先把该租户的派生事实与其 reasoning 溯源一并清空，
  再用断言事实（derived=0）做前向链，把新推断物化回 facts 表（derived=1）并落溯源。
- 这样删除一个断言事实后重跑，依赖它的推断自然消失，不静默残留。

推断的推导路径落在 PROV-O 溯源里：
- `generated_by = "reasoning:<rule_name>"`（规则名）
- `derived_from = [前提 fact_id ...]`（按链顺序）
因此 `list_derivations` 可反查任意推断的「由哪条规则、从哪些事实推出」。
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime

import aiosqlite

from ontic.domain import ontology as onto
from ontic.domain.entities import Fact, list_facts, new_id
from ontic.domain.ontology import ValidationError
from ontic.provenance.model import ProvenanceKind
from ontic.reasoning.engine import Derivation, Rule, forward_chain

# 规则名约束：标识符，便于作为 provenance.generated_by 的一部分。
RULE_NAME_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _loads(text: str | None, default):
    if text is None:
        return default
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return default


# ---- 规则 CRUD ----

async def list_rules(conn: aiosqlite.Connection, tenant_id: str) -> list[Rule]:
    rows = await conn.execute_fetchall(
        "SELECT * FROM reasoning_rules WHERE tenant_id = ? ORDER BY name", (tenant_id,)
    )
    return [
        Rule(
            tenant_id=r["tenant_id"],
            name=r["name"],
            head=r["head"],
            body=_loads(r["body"], []),
            description=r["description"],
        )
        for r in rows
    ]


async def create_rule(conn: aiosqlite.Connection, rule: Rule) -> None:
    if not RULE_NAME_PATTERN.fullmatch(rule.name or ""):
        raise ValidationError(f"非法规则名: {rule.name!r}，需匹配 ^[A-Za-z][A-Za-z0-9_]{{0,63}}$")
    if not rule.body:
        raise ValidationError("规则 body 不能为空")

    # head/body 必须是已确认的关系类型（业务规则在关系之上演算）。
    relation_names = {
        r.relation_type
        for r in await onto.list_relation_types(conn, rule.tenant_id, status="confirmed")
    }
    for predicate in [rule.head, *rule.body]:
        if predicate not in relation_names:
            raise ValidationError(
                f"谓词 {predicate!r} 不是已确认的关系类型（可用: {sorted(relation_names)}）"
            )

    await conn.execute(
        """
        INSERT INTO reasoning_rules (tenant_id, name, head, body, description, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(tenant_id, name) DO UPDATE SET
            head = excluded.head,
            body = excluded.body,
            description = excluded.description
        """,
        (
            rule.tenant_id,
            rule.name,
            rule.head,
            _dumps(rule.body),
            rule.description,
            _now_iso(),
        ),
    )
    await conn.commit()


async def delete_rule(conn: aiosqlite.Connection, tenant_id: str, name: str) -> None:
    await conn.execute(
        "DELETE FROM reasoning_rules WHERE tenant_id = ? AND name = ?", (tenant_id, name)
    )
    await conn.commit()


# ---- 运行推理 ----

def _derivation_dict(fact: Fact, deriv: Derivation) -> dict:
    return {
        "fact_id": fact.id,
        "subject": fact.subject,
        "predicate": fact.predicate,
        "object": fact.object,
        "rule_name": deriv.rule_name,
        "premises": deriv.premises,
        "valid_from": fact.valid_from.isoformat() if fact.valid_from else None,
        "valid_to": fact.valid_to.isoformat() if fact.valid_to else None,
    }


async def run_reasoning(conn: aiosqlite.Connection, tenant_id: str) -> dict:
    rules = await list_rules(conn, tenant_id)
    asserted = [f for f in await list_facts(conn, tenant_id) if not f.derived]

    # 真值维护：清空旧派生事实与 reasoning 溯源（DB + 图后端），再从断言事实重推。
    from ontic.graph import get_graph_backend

    graph = get_graph_backend()
    old_derived = await conn.execute_fetchall(
        "SELECT id FROM facts WHERE tenant_id = ? AND derived = 1", (tenant_id,)
    )
    for r in old_derived:
        await graph.delete_fact(r["id"])
    await conn.execute("DELETE FROM facts WHERE tenant_id = ? AND derived = 1", (tenant_id,))
    await conn.execute(
        "DELETE FROM provenance WHERE tenant_id = ? AND kind = ?",
        (tenant_id, ProvenanceKind.reasoning.value),
    )

    produced = forward_chain(rules, asserted)
    derivations: list[dict] = []
    for fact, deriv in produced:
        provenance_id = new_id()
        await conn.execute(
            """
            INSERT INTO provenance
                (id, tenant_id, kind, attributed_to, generated_by, derived_from, informed_by,
                 recorded_at)
            VALUES (?, ?, ?, ?, ?, ?, '[]', ?)
            """,
            (
                provenance_id,
                tenant_id,
                ProvenanceKind.reasoning.value,
                "reasoning-engine",
                f"reasoning:{deriv.rule_name}",
                _dumps(deriv.premises),
                _now_iso(),
            ),
        )
        await conn.execute(
            """
            INSERT INTO facts
                (id, tenant_id, subject, predicate, object, object_text, valid_from, valid_to,
                 recorded_at, provenance_id, derived)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
            """,
            (
                fact.id,
                tenant_id,
                fact.subject,
                fact.predicate,
                _dumps(fact.object),
                fact.object if isinstance(fact.object, str) else None,
                fact.valid_from.isoformat() if fact.valid_from else None,
                fact.valid_to.isoformat() if fact.valid_to else None,
                _now_iso(),
                provenance_id,
            ),
        )
        # 写通镜像：派生事实同步进图后端，知识浏览器无需重启即可见。
        fact.provenance_id = provenance_id
        fact.derived = True
        await graph.write_fact(fact)
        derivations.append(_derivation_dict(fact, deriv))

    await conn.commit()
    return {"derived_count": len(derivations), "derivations": derivations}


async def list_derivations(conn: aiosqlite.Connection, tenant_id: str) -> list[dict]:
    """列出当前物化的派生事实，附规则名与前提 fact_id（反查溯源）。"""
    rows = await conn.execute_fetchall(
        """
        SELECT f.id, f.subject, f.predicate, f.object, f.recorded_at,
               f.valid_from, f.valid_to, p.generated_by, p.derived_from
        FROM facts f
        LEFT JOIN provenance p ON p.id = f.provenance_id
        WHERE f.tenant_id = ? AND f.derived = 1
        ORDER BY f.recorded_at
        """,
        (tenant_id,),
    )
    return [
        {
            "fact_id": r["id"],
            "subject": r["subject"],
            "predicate": r["predicate"],
            "object": _loads(r["object"], None),
            "recorded_at": r["recorded_at"],
            "valid_from": r["valid_from"],
            "valid_to": r["valid_to"],
            "rule_name": (r["generated_by"] or "").removeprefix("reasoning:"),
            "premises": _loads(r["derived_from"], []),
        }
        for r in rows
    ]
