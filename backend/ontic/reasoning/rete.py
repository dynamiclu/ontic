"""Rete 风格的生产规则匹配（alpha 条件匹配）。

语义：规则 = 一组字段条件（field / operator / value）+ 结论。
匹配对象：实体的属性（extra_properties）加 standard_name / term_type。
确定性：纯函数匹配，不依赖 LLM。

注意：这是「简单条件匹配」，非完整 Rete 网络（增量编译优化后补）——与 semantica 的
`ReteEngine` alpha-node 条件匹配同语义、同诚实边界。
"""

from __future__ import annotations

from dataclasses import dataclass

from ontic.domain.entities import Term
from ontic.domain.ontology import ValidationError

OPERATORS = {">", "<", ">=", "<=", "==", "!=", "in", "not_in", "contains"}


@dataclass
class Condition:
    field: str
    operator: str
    value: object


@dataclass
class Rule:
    name: str
    conditions: list[Condition]
    conclusion: str


def _check(value, operator: str, expected) -> bool:
    if operator == ">":
        return value > expected
    if operator == "<":
        return value < expected
    if operator == ">=":
        return value >= expected
    if operator == "<=":
        return value <= expected
    if operator == "==":
        return value == expected
    if operator == "!=":
        return value != expected
    if operator == "in":
        return value in expected
    if operator == "not_in":
        return value not in expected
    if operator == "contains":
        return expected in value
    raise ValidationError(f"未知操作符: {operator!r}")


def match_rules(rules: list[Rule], terms: list[Term]) -> list[dict]:
    """对每条规则，找出满足所有条件的实体，返回 {node_key, rule, conclusion}。"""
    matches: list[dict] = []
    for term in terms:
        attrs = {
            "standard_name": term.standard_name,
            "term_type": term.term_type,
            **term.extra_properties,
        }
        for rule in rules:
            ok = True
            for cond in rule.conditions:
                if cond.field not in attrs:
                    ok = False
                    break
                if cond.operator not in OPERATORS:
                    raise ValidationError(f"未知操作符: {cond.operator!r}")
                if not _check(attrs[cond.field], cond.operator, cond.value):
                    ok = False
                    break
            if ok:
                matches.append(
                    {
                        "node_key": term.node_key,
                        "rule": rule.name,
                        "conclusion": rule.conclusion,
                    }
                )
    return matches
