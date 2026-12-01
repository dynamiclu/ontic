"""Datalog 引擎：递归规则 + 前向链求值（不动点）。

二元谓词，对应 ontic 的关系事实 (subject, predicate, object)。
语法（每行一条规则，`:-` 分隔，变量以 `?` 开头，常量不加前缀）：

    IS_DESCENDANT_OF(?X, ?Y) :- IS_CHILD_OF(?X, ?Y)
    IS_DESCENDANT_OF(?X, ?Z) :- IS_CHILD_OF(?X, ?Y), IS_DESCENDANT_OF(?Y, ?Z)

支持递归与多条同 head 规则，结果可解释（规则名 + 前提 fact_id）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ontic.domain.entities import Fact, new_id
from ontic.domain.ontology import ValidationError

_ATOM_RE = re.compile(
    r"([A-Za-z_][A-Za-z0-9_]*)\s*\(\s*([^,()]+)\s*,\s*([^,()]+)\s*\)"
)


@dataclass
class Atom:
    predicate: str
    args: tuple[str, str]


@dataclass
class DatalogRule:
    head: Atom
    body: list[Atom]


@dataclass
class DatalogResult:
    fact: Fact
    rule_name: str
    premises: list[str]


def _is_var(arg: str) -> bool:
    return arg.startswith("?")


def _parse_atom(text: str) -> Atom:
    m = _ATOM_RE.search(text)
    if not m:
        raise ValidationError(f"无法解析原子: {text!r}")
    return Atom(predicate=m.group(1), args=(m.group(2).strip(), m.group(3).strip()))


def parse_program(program: str) -> list[DatalogRule]:
    """解析 Datalog 程序：每行一条规则，`head :- body`，body 用逗号分隔原子。"""
    rules: list[DatalogRule] = []
    for line in program.splitlines():
        line = line.strip().rstrip(".")
        if not line or line.startswith("#"):
            continue
        if ":-" not in line:
            raise ValidationError(f"规则缺少 ':-': {line!r}")
        head_text, body_text = line.split(":-", 1)
        head = _parse_atom(head_text)
        body = [
            Atom(predicate=m.group(1), args=(m.group(2).strip(), m.group(3).strip()))
            for m in _ATOM_RE.finditer(body_text)
        ]
        if not body:
            raise ValidationError(f"规则 body 不能为空: {line!r}")
        rules.append(DatalogRule(head=head, body=body))
    return rules


def _unify(arg: str, value, binding: dict) -> bool:
    if _is_var(arg):
        if arg in binding:
            return binding[arg] == value
        binding[arg] = value
        return True
    return arg == value


def _subst(arg: str, binding: dict):
    return binding[arg] if _is_var(arg) else arg


def _apply_rule(rule: DatalogRule, edb: dict[tuple, str]):
    """对一条规则做递归 join，产出 (head_tuple, premise_ids)。"""
    out: list[tuple[tuple, list[str]]] = []

    def walk(i: int, binding: dict, premise_ids: list[str]) -> None:
        if i == len(rule.body):
            subject = _subst(rule.head.args[0], binding)
            obj = _subst(rule.head.args[1], binding)
            out.append(((subject, rule.head.predicate, obj), premise_ids))
            return
        atom = rule.body[i]
        for (s, p, o), fid in edb.items():
            if p != atom.predicate:
                continue
            b2 = dict(binding)
            if not _unify(atom.args[0], s, b2):
                continue
            if not _unify(atom.args[1], o, b2):
                continue
            walk(i + 1, b2, premise_ids + [fid])

    walk(0, {}, [])
    return out


def evaluate(
    rules: list[DatalogRule], facts: list[Fact], tenant_id: str
) -> list[DatalogResult]:
    """对关系事实做 Datalog 求值到不动点，返回新推导的事实与前提。"""
    edb: dict[tuple, str] = {}
    for f in facts:
        if isinstance(f.object, str):
            edb.setdefault((f.subject, f.predicate, f.object), f.id)

    results: list[DatalogResult] = []
    changed = True
    while changed:
        changed = False
        for rule in rules:
            for head_tuple, premise_ids in _apply_rule(rule, edb):
                if head_tuple in edb:
                    continue
                fid = new_id()
                edb[head_tuple] = fid
                head = Fact(
                    id=fid,
                    tenant_id=tenant_id,
                    subject=head_tuple[0],
                    predicate=head_tuple[1],
                    object=head_tuple[2],
                    derived=True,
                )
                results.append(
                    DatalogResult(fact=head, rule_name=rule.head.predicate, premises=premise_ids)
                )
                changed = True
    return results
