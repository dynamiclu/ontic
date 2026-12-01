"""确定性推理引擎：规则模型 + 前向链 + 推导路径。

语义（P2 首版，覆盖「层级传递 / 组合 / 传递闭包」这一最有价值、可解释的子集）：
一条规则 = `head` 结论谓词 + `body` 前提谓词链。`body = [r1, r2, ..., rn]` 表示：

    对任意事实链  x0 -r1-> x1 -r2-> x2 ... -rn-> xn，推出  x0 -head-> xn

- n = 1：别名/重命名
- n = 2：组合（A -IS_LOCATED_IN-> B -IS_LOCATED_IN-> C ⇒ A -IS_LOCATED_IN-> C，即传递闭包）
- n >= 3：多跳组合

设计要点（见 CONTEXT.md「确定性推理」）：
- **确定性**：纯函数、不依赖 LLM、结果可复现；fixpoint 迭代到不动点。
- **可解释**：每条推断带 `Derivation`（rule_name + 前提 fact_id 列表）。
- **真值维护**：由 `reasoning/service.py` 以「重算并替换」实现——重跑前清空派生事实，
  被删除的事实所支撑的推断自然消失（不静默残留）。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, Field

from ontic.domain.entities import Fact, new_id


class Rule(BaseModel):
    """业务规则。`head`/`body` 引用已确认的关系类型（上层负责校验）。"""

    tenant_id: str
    name: str
    head: str  # 结论关系类型
    body: list[str] = Field(default_factory=list)  # 前提关系链，按序 join
    description: str | None = None


@dataclass
class Derivation:
    """一条推断的推导路径：可逐层展开。"""

    inferred_fact_id: str
    rule_name: str
    premises: list[str]  # 前提 fact_id（按链顺序）


def _canon(fact: Fact) -> tuple[str, str, str]:
    """事实的规范键，用于去重。object 用 JSON 保真（str/int/float 边界）。"""
    return (
        fact.subject,
        fact.predicate,
        json.dumps(fact.object, ensure_ascii=False, sort_keys=True),
    )


def _match_rule(by_predicate: dict[str, list[Fact]], rule: Rule):
    """对一条规则做多跳 join，产出 (subject, object, premise_facts)。"""
    if not rule.body:
        return

    # 首跳：body[0] 的所有关系事实（object 必须是 node_key，即字符串）。
    paths: list[tuple[str, str, list[Fact]]] = []
    for f in by_predicate.get(rule.body[0], []):
        if isinstance(f.object, str):
            paths.append((f.subject, f.object, [f]))

    # 后续跳：按「上一跳的 object == 本跳的 subject」连接。
    for predicate in rule.body[1:]:
        nxt: list[tuple[str, str, list[Fact]]] = []
        for start, current, chain in paths:
            for f in by_predicate.get(predicate, []):
                if isinstance(f.object, str) and f.subject == current:
                    nxt.append((start, f.object, chain + [f]))
        paths = nxt
        if not paths:
            return

    yield from ((s, o, chain) for s, o, chain in paths)


def _intersect_valid(chain: list[Fact]) -> tuple[datetime | None, datetime | None]:
    """推导事实的有效区间 = 前提区间交集。None 视为开区间（-∞ / +∞）。"""
    starts = [f.valid_from for f in chain if f.valid_from is not None]
    ends = [f.valid_to for f in chain if f.valid_to is not None]
    start = max(starts) if starts else None
    end = min(ends) if ends else None
    return start, end


def _is_empty_interval(start: datetime | None, end: datetime | None) -> bool:
    return start is not None and end is not None and start > end


def forward_chain(rules: list[Rule], facts: list[Fact]) -> list[tuple[Fact, Derivation]]:
    """对 facts 做前向链推理到不动点，返回 (新推断事实, 推导) 列表。

    - 只产出「尚未存在」的推断（对已有事实去重，保证终止）。
    - `facts` 可含已推断事实——传递闭包需要派生事实参与后续连接。
    """
    if not rules:
        return []

    existing = {_canon(f) for f in facts}
    working = list(facts)
    produced: list[tuple[Fact, Derivation]] = []

    changed = True
    while changed:
        changed = False
        by_predicate: dict[str, list[Fact]] = {}
        for f in working:
            by_predicate.setdefault(f.predicate, []).append(f)

        for rule in rules:
            for subject, obj, chain in _match_rule(by_predicate, rule):
                valid_from, valid_to = _intersect_valid(chain)
                if _is_empty_interval(valid_from, valid_to):
                    continue  # 前提区间永不同时为真，不物化
                head_fact = Fact(
                    id=new_id(),
                    tenant_id=rule.tenant_id,
                    subject=subject,
                    predicate=rule.head,
                    object=obj,
                    valid_from=valid_from,
                    valid_to=valid_to,
                    derived=True,
                )
                key = _canon(head_fact)
                if key in existing:
                    continue
                existing.add(key)
                working.append(head_fact)
                produced.append(
                    (
                        head_fact,
                        Derivation(
                            inferred_fact_id=head_fact.id,
                            rule_name=rule.name,
                            premises=[f.id for f in chain],
                        ),
                    )
                )
                changed = True

    return produced
