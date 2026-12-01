"""检索质量回归：跑一组 ground-truth 问题，评估实体/谓词召回。

不依赖 LLM，只评估「检索」这一层——这是回答准确度的地基。改检索/实体匹配后跑一遍，
就能量化是否变好/变差。

用法（在 backend 目录）：
    .venv/bin/python scripts/run_eval.py
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from ontic import agent
from ontic.db import get_conn

TENANT = "default"
QUESTIONS = json.loads(Path("eval/questions.json").read_text(encoding="utf-8"))


async def main() -> None:
    conn = await get_conn()
    try:
        total_entity = total_pred = 0
        hit_entity = hit_pred = 0
        passed = 0
        for item in QUESTIONS:
            q = item["question"]
            entities = await agent.resolve_entities(conn, TENANT, q)
            graph = await agent.retrieve_graph_context(conn, TENANT, q)
            got_entities = {e["node_key"] for e in entities}
            got_preds = {f["predicate"] for f in graph["facts"]}
            exp_entities = set(item.get("expected_entities", []))
            exp_preds = set(item.get("expected_predicates", []))

            e_hit = len(exp_entities & got_entities)
            p_hit = len(exp_preds & got_preds)
            total_entity += len(exp_entities)
            hit_entity += e_hit
            total_pred += len(exp_preds)
            hit_pred += p_hit

            ok = e_hit == len(exp_entities) and p_hit == len(exp_preds)
            passed += int(ok)
            print(f"[{'OK' if ok else 'MISS'}] {q}")
            print(f"    实体 {e_hit}/{len(exp_entities)}  谓词 {p_hit}/{len(exp_preds)}")
            if e_hit < len(exp_entities):
                print(f"    缺实体: {sorted(exp_entities - got_entities)}")
            if p_hit < len(exp_preds):
                print(f"    缺谓词: {sorted(exp_preds - got_preds)}")

        print()
        print(f"通过 {passed}/{len(QUESTIONS)} 题")
        print(f"实体召回 {hit_entity}/{total_entity}  谓词召回 {hit_pred}/{total_pred}")
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
